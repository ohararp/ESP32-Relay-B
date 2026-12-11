// Board checks at start-up and on demand (bringup_logic.h has the rules).
#pragma once

#include "bringup_logic.h"
#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

// Load the locked-in record and write the checks to the log 20 s after
// start-up, once the meter has had its first readings. Call last in app_main.
void bringup_start(void);

// Run the checks now. Returns the number written to out[].
int bringup_checks(bringup_check_t *out, int max);

// The locked-in record; false if there is none.
bool bringup_record(bringup_record_t *out);

// Lock in the present values as this board's record. NULL on success, else
// why not (a failed check, no mains, relay on).
const char *bringup_lock(void);

// Forget the record.
void bringup_unlock(void);

#ifdef __cplusplus
}
#endif
