// Access code for the changes that need someone at the device (access_logic.h).
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

// Make a new code, good for 5 minutes. It is also written to the log, for a
// board without a display.
void access_code_new(void);

// Copy the code (needs 7 bytes). Returns the seconds it is still good for, 0 = none.
uint32_t access_code_get(char *buf, size_t len);

// True if `given` is the code in force.
bool access_code_check(const char *given);

#ifdef __cplusplus
}
#endif
