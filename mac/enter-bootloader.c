// clang enter-bootloader.c -framework IOKit -framework CoreFoundation -o enter-bootloader
#include <CoreFoundation/CoreFoundation.h>
#include <IOKit/hid/IOHIDManager.h>
#include <stdio.h>
#include <unistd.h>

int main(void) {
    IOHIDManagerRef manager = IOHIDManagerCreate(kCFAllocatorDefault, 0);
    const void *keys[] = {CFSTR(kIOHIDProductKey)};
    const void *values[] = {CFSTR("Agent Input Keyboard")};
    CFDictionaryRef match = CFDictionaryCreate(NULL, keys, values, 1,
        &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
    IOHIDManagerSetDeviceMatching(manager, match);
    CFRelease(match);
    CFSetRef devices = IOHIDManagerCopyDevices(manager);
    if (!devices || CFSetGetCount(devices) != 1) {
        fprintf(stderr, "Connect exactly one Agent Input Keyboard.\n");
        return 1;
    }
    const void *entry;
    CFSetGetValues(devices, &entry);
    IOHIDDeviceRef device = (IOHIDDeviceRef)entry;
    IOReturn status = IOHIDDeviceOpen(device, kIOHIDOptionsTypeNone);
    if (status == kIOReturnSuccess) {
        // Report ID 1, then the keyboard LED mask. Establish a baseline
        // even on hosts that send no initial LED report at enumeration.
        uint8_t report[] = {1, 0};
        status = IOHIDDeviceSetReport(device, kIOHIDReportTypeOutput,
                                     report[0], report, sizeof(report));
        if (status == kIOReturnSuccess) {
            usleep(100000);
            report[1] = 4;
            status = IOHIDDeviceSetReport(device, kIOHIDReportTypeOutput,
                                         report[0], report, sizeof(report));
        }
        IOHIDDeviceClose(device, kIOHIDOptionsTypeNone);
    }
    CFRelease(devices);
    CFRelease(manager);
    if (status != kIOReturnSuccess) {
        fprintf(stderr, "HID returned 0x%x. Check whether the USB serial port already appeared.\n",
                (unsigned)status);
        return 1;
    }
    return 0;
}
