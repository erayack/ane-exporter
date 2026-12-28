// Read-only IOReport, Mach VM and sysctl. No shell, subprocess or inference runtime.
#include "sampler.h"
#include <CoreFoundation/CoreFoundation.h>
#include <dlfcn.h>
#include <mach/mach.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include <sys/sysctl.h>
#include <time.h>

#define LEN(a) (sizeof(a)/sizeof((a)[0]))
#define NS 1000000000.0
double monotonic_now(void) { return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)/NS; }

// Undocumented ABI. Resolve at runtime so missing symbols fail at startup with a name.
static struct {
    CFDictionaryRef (*CopyChannelsInGroup)(CFStringRef,CFStringRef,uint64_t,uint64_t,uint64_t);
    void (*MergeChannels)(CFDictionaryRef,CFDictionaryRef,CFTypeRef);
    CFTypeRef (*CreateSubscription)(void *,CFDictionaryRef,CFMutableDictionaryRef *,uint64_t,CFTypeRef);
    CFDictionaryRef (*CreateSamples)(CFTypeRef,CFMutableDictionaryRef,CFTypeRef);
    CFDictionaryRef (*CreateSamplesDelta)(CFDictionaryRef,CFDictionaryRef,CFTypeRef);
    CFStringRef (*ChannelGetChannelName)(CFDictionaryRef);
    CFStringRef (*ChannelGetUnitLabel)(CFDictionaryRef);
    int64_t (*SimpleGetIntegerValue)(CFDictionaryRef,int32_t);
} io;

enum { ANE, CPU, GPU, DRAM, NDOMAINS };
static const char *domains[]={"ane","cpu","gpu","dram"};
static const struct { const char *source, *metric; } events[]={
    {"ANECPU Commands Sent","commands"},
    {"ANECPU Responses Received","responses"},
    {"Total Interrupts","interrupts"},
    {"Number Power Ups","power_ups"},
    {"Number Power Downs","power_downs"},
    {"Memory Alloc Requests","memory_alloc_requests"},
    {"Memory Free Requests","memory_free_requests"},
    {"H2T Buffer Responses","h2t_buffer_responses"},
    {"T2H Buffer Notifications","t2h_buffer_notifications"},
    {"T2H IO Commands","t2h_io_commands"},
    {"ANECPU Log Messages","log_messages"}
};

typedef struct {
    double joules[NDOMAINS];
    uint64_t counts[LEN(events)];
    bool energy_ok[NDOMAINS], event_ok[LEN(events)];
} Counters;
static Counters window, total;
static CFTypeRef subscription;
static CFMutableDictionaryRef channels;
static CFDictionaryRef baseline;
static host_t host;
static vm_size_t page;
static uint64_t ram, used, samples, errors, bad_deltas;
static int thermal;
static double tick, duration, timestamp, cost, started;
static bool valid, memory_ok;

static double scale(const char *unit) {
    if (!strcmp(unit,"J")) return 1;
    if (!strcmp(unit,"mJ")) return 1e-3;
    if (!strcmp(unit,"uJ") || !strcmp(unit,"µJ") || !strcmp(unit,"μJ")) return 1e-6;
    if (!strcmp(unit,"nJ")) return 1e-9;
    return 0;
}
static int domain_index(const char *name) {
    if (!strcmp(name,"ANE") || !strcmp(name,"ANE Energy")) return ANE;
    if (!strcmp(name,"CPU Energy")) return CPU;
    if (!strcmp(name,"GPU Energy")) return GPU;
    if (!strcmp(name,"DRAM") || !strcmp(name,"DRAM Energy")) return DRAM;
    return -1;
}
static int event_index(const char *name) {
    for (size_t i=0;i<LEN(events);i++) if (!strcmp(name,events[i].source)) return (int)i;
    return -1;
}
static bool channel_name(CFDictionaryRef row, char name[128]) {
    CFStringRef key=io.ChannelGetChannelName(row);
    return key && CFStringGetCString(key,name,128,kCFStringEncodingUTF8);
}

bool sampler_init(void) {
    void *lib=dlopen("/usr/lib/libIOReport.dylib",RTLD_NOW|RTLD_LOCAL);
    if (!lib) { fprintf(stderr,"IOReport: %s\n",dlerror()); return false; }
#define LOAD(f) do { io.f=dlsym(lib,"IOReport" #f); if (!io.f) { fprintf(stderr,"Missing IOReport%s\n",#f); return false; } } while (0)
    LOAD(CopyChannelsInGroup); LOAD(MergeChannels); LOAD(CreateSubscription);
    LOAD(CreateSamples); LOAD(CreateSamplesDelta); LOAD(ChannelGetChannelName);
    LOAD(ChannelGetUnitLabel); LOAD(SimpleGetIntegerValue);
#undef LOAD
    CFDictionaryRef energy=io.CopyChannelsInGroup(CFSTR("Energy Model"),NULL,0,0,0);
    CFDictionaryRef driver=io.CopyChannelsInGroup(CFSTR("H11ANE"),CFSTR("H11ANE Events"),0,0,0);
    if (!energy && !driver) return false;
    CFMutableDictionaryRef wanted=CFDictionaryCreateMutableCopy(NULL,0,energy?energy:driver);
    if (energy && driver) io.MergeChannels(wanted,driver,NULL);
    if (energy) CFRelease(energy);
    if (driver) CFRelease(driver);

    // Keep only the known scalar channels. Exclude subdomains to avoid double counting.
    CFArrayRef rows=CFDictionaryGetValue(wanted,CFSTR("IOReportChannels"));
    if (!rows || CFGetTypeID(rows)!=CFArrayGetTypeID()) { CFRelease(wanted); return false; }
    CFMutableArrayRef keep=CFArrayCreateMutable(NULL,0,&kCFTypeArrayCallBacks);
    for (CFIndex i=0;i<CFArrayGetCount(rows);i++) {
        CFDictionaryRef row=CFArrayGetValueAtIndex(rows,i);
        char name[128];
        if (channel_name(row,name) && (domain_index(name)>=0 || event_index(name)>=0))
            CFArrayAppendValue(keep,row);
    }
    CFDictionarySetValue(wanted,CFSTR("IOReportChannels"),keep);
    if (CFArrayGetCount(keep)) subscription=io.CreateSubscription(NULL,wanted,&channels,0,NULL);
    CFRelease(keep);
    CFRelease(wanted);
    if (!subscription || !channels) return false;
    size_t size=sizeof(ram);
    if (sysctlbyname("hw.memsize",&ram,&size,NULL,0)) ram=0;
    host=mach_host_self();
    host_page_size(host,&page);
    baseline=io.CreateSamples(subscription,channels,NULL);
    tick=monotonic_now();
    started=clock_gettime_nsec_np(CLOCK_REALTIME)/NS;
    return baseline!=NULL;
}

static void accumulate(CFDictionaryRef row) {
    char name[128],unit[24];
    if (!channel_name(row,name)) return;
    int d=domain_index(name),e=event_index(name);
    if (d<0 && e<0) return;
    int64_t value=io.SimpleGetIntegerValue(row,0);
    if (value<0) { bad_deltas++; return; }
    if (d>=0) {
        CFStringRef u=io.ChannelGetUnitLabel(row);
        if (!u || !CFStringGetCString(u,unit,sizeof(unit),kCFStringEncodingUTF8) || !scale(unit)) {
            bad_deltas++; return;
        }
        window.energy_ok[d]=true;
        window.joules[d]+=value*scale(unit);
    } else {
        window.event_ok[e]=true;
        window.counts[e]+=(uint64_t)value;
    }
}

bool sample(void) {
    double begin=monotonic_now();
    valid=false;
    memset(&window,0,sizeof(window));
    CFDictionaryRef current=io.CreateSamples(subscription,channels,NULL);
    if (!current) { errors++; return false; }
    double now=monotonic_now();
    duration=now-tick;
    tick=now;
    CFDictionaryRef delta=io.CreateSamplesDelta(baseline,current,NULL);
    CFRelease(baseline);
    baseline=current;
    if (!delta) { errors++; return false; }
    CFArrayRef rows=CFDictionaryGetValue(delta,CFSTR("IOReportChannels"));
    if (rows && CFGetTypeID(rows)==CFArrayGetTypeID() && duration>0) {
        for (CFIndex i=0;i<CFArrayGetCount(rows);i++)
            accumulate(CFArrayGetValueAtIndex(rows,i));
    }
    CFRelease(delta);
    for (size_t i=0;i<NDOMAINS;i++) {
        valid |= window.energy_ok[i];
        total.joules[i]+=window.joules[i];
    }
    for (size_t i=0;i<LEN(events);i++) {
        valid |= window.event_ok[i];
        total.counts[i]+=window.counts[i];
    }
    if (!valid) { errors++; return false; }
    vm_statistics64_data_t vm;
    mach_msg_type_number_t count=HOST_VM_INFO64_COUNT;
    memory_ok=page && host_statistics64(host,HOST_VM_INFO64,(host_info64_t)&vm,&count)==KERN_SUCCESS;
    if (memory_ok) used=((uint64_t)vm.internal_page_count+vm.wire_count+vm.compressor_page_count)*page;
    thermal=thermal_state();
    timestamp=clock_gettime_nsec_np(CLOCK_REALTIME)/NS;
    samples++;
    cost=monotonic_now()-begin;
    return true;
}

// Format on scrape only. Scraping does not drive IOReport or advance counters.
size_t render(char *out, size_t capacity) {
    size_t n=0;
#define EMIT(...) do { int len=snprintf(out+n,capacity-n,__VA_ARGS__); if (len<0 || (size_t)len>=capacity-n) return 0; n+=(size_t)len; } while (0)
#define DESC(k,t,h) EMIT("# HELP " k " " h "\n# TYPE " k " " t "\n")
#define METRIC(k,t,h,v) do { DESC(k,t,h); EMIT(k " %.15g\n",(double)(v)); } while (0)
    METRIC("ane_exporter_start_time_seconds","gauge","Exporter start time in Unix seconds.",started);
    METRIC("ane_exporter_sample_success","gauge","Whether the last IOReport delta had a valid channel.",valid);
    METRIC("ane_exporter_last_sample_timestamp_seconds","gauge","Last valid sample in Unix seconds.",timestamp);
    METRIC("ane_exporter_samples_total","counter","Valid sample windows.",samples);
    METRIC("ane_exporter_sample_errors_total","counter","Failed sample windows.",errors);
    METRIC("ane_exporter_invalid_deltas_total","counter","Negative deltas or unknown energy units discarded.",bad_deltas);
    if (!valid) return n;
    METRIC("ane_exporter_window_seconds","gauge","Elapsed monotonic sampling interval.",duration);
    METRIC("ane_exporter_sample_duration_seconds","gauge","Last sample collection time.",cost);
    METRIC("apple_ane_energy_available","gauge","ANE energy channel available.",window.energy_ok[ANE]);
    METRIC("apple_ane_commands_available","gauge","ANE command channel available.",window.event_ok[0]);
    DESC("apple_soc_power_watts","gauge","System-wide IOReport energy delta divided by elapsed seconds.");
    for (size_t i=0;i<NDOMAINS;i++) if (window.energy_ok[i])
        EMIT("apple_soc_power_watts{domain=\"%s\"} %.12g\n",domains[i],window.joules[i]/duration);
    DESC("apple_soc_energy_joules_total","counter","Accumulated system-wide modeled energy since exporter start.");
    for (size_t i=0;i<NDOMAINS;i++) if (window.energy_ok[i])
        EMIT("apple_soc_energy_joules_total{domain=\"%s\"} %.15g\n",domains[i],total.joules[i]);
    for (size_t i=0;i<LEN(events);i++) if (window.event_ok[i]) {
        const char *k=events[i].metric;
        EMIT("# HELP apple_ane_%s_total H11ANE %s since exporter start.\n"
             "# TYPE apple_ane_%s_total counter\napple_ane_%s_total %llu\n",
             k,events[i].source,k,k,(unsigned long long)total.counts[i]);
    }
    if (ram) METRIC("apple_memory_total_bytes","gauge","Physical unified memory.",ram);
    if (memory_ok) METRIC("apple_memory_used_bytes","gauge","Mach internal plus wired plus compressed bytes.",used);
    METRIC("apple_thermal_state","gauge","macOS pressure: 0 nominal, 1 fair, 2 serious, 3 critical.",thermal);
    return n;
}
