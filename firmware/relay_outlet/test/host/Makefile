# Host unit tests for the pure logic (no ESP-IDF needed):  make test
CC      ?= cc
CFLAGS  := -std=c11 -Wall -Wextra -Werror -O1 -g -I. \
           -I../../components/zcd/include \
           -I../../components/bl0937/include \
           -I../../components/eeprom_at24/include \
           -I../../components/meter/include \
           -I../../components/scheduler/include \
           -I../../components/oled/include \
           -I../../components/web_server/include \
           -I../../components/storage/include \
           -I../../components/bringup/include \
           -I../../components/access/include \
           -I../../components/relay_ctrl/include \
           -I../../components/net_wifi/include \
           -I../../components/settings/include -Istubs
TESTS   := test_zc_track test_bl0937_calc test_energy_ckpt test_meter_logic test_sched_logic test_oled_shift test_web_form test_storage_logic test_net_retry test_relay_logic test_settings_json test_access_logic test_bringup_logic

.PHONY: test clean
test: $(TESTS)
	@for t in $(TESTS); do ./$$t || exit 1; done
	@echo "all host tests passed"

%: %.c check.h
	$(CC) $(CFLAGS) -o $@ $< -lm

clean:
	rm -f $(TESTS)
