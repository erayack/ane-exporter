// Single-threaded bounded nonblocking HTTP. A stalled scrape cannot block sampling.
#include "sampler.h"
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

enum { CLIENTS=16 };
typedef struct {
    double deadline;
    size_t read, sent, size;
    char request[4096], reply[METRIC_CAPACITY+256];
} Client;
static Client clients[CLIENTS+1];

static int number(const char *arg,int min,int max) {
    char *tail;
    long n=strtol(arg,&tail,10);
    if (*tail || n<min || n>max) { fprintf(stderr,"Expected integer %d–%d\n",min,max); exit(2); }
    return (int)n;
}
static bool nonblocking(int fd) {
    return fcntl(fd,F_SETFL,O_NONBLOCK)==0 && fcntl(fd,F_SETFD,FD_CLOEXEC)==0;
}
static int listen_on(int port) {
    int fd=socket(AF_INET,SOCK_STREAM,0);
    if (fd<0) return -1;
    int yes=1;
    struct sockaddr_in addr={.sin_family=AF_INET,.sin_port=htons(port),.sin_addr.s_addr=htonl(INADDR_LOOPBACK)};
    if (!nonblocking(fd) || setsockopt(fd,SOL_SOCKET,SO_REUSEADDR,&yes,sizeof(yes)) ||
        bind(fd,(struct sockaddr *)&addr,sizeof(addr)) || listen(fd,CLIENTS)) {
        perror("listen"); close(fd); return -1;
    }
    return fd;
}
static bool serve(struct pollfd *p,Client *c) {
    if (p->revents&(POLLHUP|POLLERR|POLLNVAL)) return false;
    if (p->revents&POLLIN) {
        ssize_t n=recv(p->fd,c->request+c->read,sizeof(c->request)-1-c->read,0);
        if (n<=0) return n<0 && (errno==EAGAIN || errno==EINTR);
        c->read+=(size_t)n;
        c->request[c->read]=0;
        if (!strstr(c->request,"\r\n\r\n")) return c->read<sizeof(c->request)-1;
        char data[METRIC_CAPACITY];
        bool ok=!strncmp(c->request,"GET /metrics HTTP/1.",20);
        size_t len=ok?render(data,sizeof(data)):0;
        const char *status=!ok?"404 Not Found":len?"200 OK":"500 Internal Server Error";
        int h=snprintf(c->reply,sizeof(c->reply),
            "HTTP/1.1 %s\r\nContent-Type: text/plain; version=0.0.4; charset=utf-8\r\n"
            "Cache-Control: no-store\r\nConnection: close\r\nContent-Length: %zu\r\n\r\n",status,len);
        if (h<0 || (size_t)h+len>sizeof(c->reply)) return false;
        memcpy(c->reply+h,data,len);
        c->size=(size_t)h+len;
        p->events=POLLOUT;
    }
    if (p->revents&POLLOUT) {
        ssize_t n=send(p->fd,c->reply+c->sent,c->size-c->sent,0);
        if (n<=0) return n<0 && (errno==EAGAIN || errno==EINTR);
        c->sent+=(size_t)n;
    }
    return !c->size || c->sent<c->size;
}

int main(int argc,char **argv) {
    int port=9811,ms=1000;
    bool once=false;
    for (int i=1;i<argc;i++) {
        if (!strcmp(argv[i],"--once")) once=true;
        else if (!strcmp(argv[i],"--port") && i+1<argc) port=number(argv[++i],1024,65535);
        else if (!strcmp(argv[i],"--interval-ms") && i+1<argc) ms=number(argv[++i],100,10000);
        else { fprintf(stderr,"Usage: ane-exporter [--once] [--port 9811] [--interval-ms 1000]\n"); return 2; }
    }
    if (!sampler_init()) { fprintf(stderr,"Cannot subscribe to IOReport on this Mac.\n"); return 1; }
    if (once) {
        struct timespec delay={ms/1000,(ms%1000)*1000000L};
        nanosleep(&delay,NULL);
        char out[METRIC_CAPACITY];
        bool ok=sample();
        size_t n=render(out,sizeof(out));
        return !(n && fwrite(out,1,n,stdout)==n && ok);
    }
    signal(SIGPIPE,SIG_IGN);
    struct pollfd fds[CLIENTS+1];
    fds[0]=(struct pollfd){.fd=listen_on(port),.events=POLLIN};
    if (fds[0].fd<0) return 1;
    for (int i=1;i<=CLIENTS;i++) fds[i]=(struct pollfd){.fd=-1};
    fprintf(stderr,"ane-exporter http://127.0.0.1:%d/metrics (%d ms)\n",port,ms);
    double interval=ms/1000.0,next=monotonic_now()+interval;
    for (;;) {
        double now=monotonic_now();
        if (now>=next) {
            sample();
            next+=interval;
            now=monotonic_now();
            if (next<=now) next=now+interval;
        }
        double wake=next;
        for (int i=1;i<=CLIENTS;i++) if (fds[i].fd>=0) wake=fmin(wake,clients[i].deadline);
        int ready=poll(fds,CLIENTS+1,(int)ceil(fmax(0,wake-now)*1000));
        if (ready<0) { if (errno==EINTR) continue; perror("poll"); return 1; }
        now=monotonic_now();
        for (int i=1;i<=CLIENTS;i++) if (fds[i].fd>=0) {
            if (now>=clients[i].deadline || !serve(&fds[i],&clients[i])) {
                close(fds[i].fd); fds[i].fd=-1;
            }
        }
        if (fds[0].revents&POLLIN) {
            int fd=accept(fds[0].fd,NULL,NULL);
            if (fd<0) continue;
            int slot=1;
            while (slot<=CLIENTS && fds[slot].fd>=0) slot++;
            if (slot>CLIENTS || !nonblocking(fd)) { close(fd); continue; }
            clients[slot]=(Client){.deadline=now+2};
            fds[slot]=(struct pollfd){.fd=fd,.events=POLLIN};
        }
    }
}
