// Bench test only (CONFIG_OUTLET_SIM_SIGNALS): drive the meter and zero-cross
// inputs from inside the chip so the firmware can run without the board.
#pragma once

// Call after zcd_init() and bl0937_init().
void sim_signals_start(void);
