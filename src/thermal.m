// The only Objective-C: the supported macOS thermal pressure API.
#import <Foundation/Foundation.h>
int thermal_state(void) {
    @autoreleasepool { return (int)NSProcessInfo.processInfo.thermalState; }
}
