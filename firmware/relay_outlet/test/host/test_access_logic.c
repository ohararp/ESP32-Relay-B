#include "check.h"
#include "access_logic.h"

#define S(x) ((int64_t)(x) * 1000000LL)

int main(void)
{
    access_t a = {0};

    // No code yet: nothing is accepted.
    CHECK(access_left_s(&a, S(10)) == 0);
    CHECK(!access_check(&a, "000000", S(10)));
    CHECK(!access_check(&a, "", S(10)));
    CHECK(!access_check(&a, NULL, S(10)));

    // Six digits, leading zeros kept.
    access_new(&a, 1234567, S(100));
    CHECK(strcmp(a.code, "234567") == 0);
    access_new(&a, 42, S(100));
    CHECK(strcmp(a.code, "000042") == 0);
    access_new(&a, 4000999999u, S(100));
    CHECK(strlen(a.code) == 6);

    // Good for 5 minutes.
    access_new(&a, 123456, S(100));
    CHECK(access_left_s(&a, S(100)) == 300);
    CHECK(access_left_s(&a, S(399) + 1) == 1);
    CHECK(access_check(&a, "123456", S(100)));
    CHECK(access_check(&a, "123456", S(399)));       // more than once is fine
    CHECK(access_check(&a, " 123456 ", S(399)));     // typed with spaces
    CHECK(!access_check(&a, "123456", S(400)));      // expired
    CHECK(access_left_s(&a, S(400)) == 0);

    // Wrong, short, long and empty codes are refused.
    access_new(&a, 123456, S(0));
    CHECK(!access_check(&a, "123457", S(1)));
    CHECK(!access_check(&a, "12345", S(1)));
    CHECK(!access_check(&a, "1234567", S(1)));
    CHECK(!access_check(&a, "", S(1)));
    CHECK(access_check(&a, "123456", S(1)));         // four wrong tries: still good
    // The fifth wrong try cancels the code, even for the right one afterwards.
    CHECK(!access_check(&a, "999999", S(2)));
    CHECK(!access_check(&a, "123456", S(2)));
    CHECK(access_left_s(&a, S(2)) == 0);

    // A new code starts with a clean count.
    access_new(&a, 654321, S(10));
    for (int i = 0; i < ACCESS_TRIES_MAX - 1; i++) CHECK(!access_check(&a, "000000", S(11)));
    CHECK(access_check(&a, "654321", S(11)));

    TEST_DONE("access_logic");
    return 0;
}
