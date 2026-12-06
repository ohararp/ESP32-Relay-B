# Host unit tests for the pure logic (no ESP-IDF needed):  make test
CC      ?= cc
CFLAGS  := -std=c11 -Wall -Wextra -Werror -O1 -g -I. \
           -I../../components/zcd/include
TESTS   := test_zc_track

.PHONY: test clean
test: $(TESTS)
	@for t in $(TESTS); do ./$$t || exit 1; done
	@echo "all host tests passed"

%: %.c check.h
	$(CC) $(CFLAGS) -o $@ $< -lm

clean:
	rm -f $(TESTS)
