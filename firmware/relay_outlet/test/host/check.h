// Minimal test helpers.
#pragma once
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

static int checks_run;

#define CHECK(cond)                                                              \
    do {                                                                         \
        checks_run++;                                                            \
        if (!(cond)) {                                                           \
            fprintf(stderr, "%s:%d: CHECK failed: %s\n", __FILE__, __LINE__, #cond); \
            exit(1);                                                             \
        }                                                                        \
    } while (0)

#define CHECK_NEAR(a, b, tol)                                                    \
    do {                                                                         \
        checks_run++;                                                            \
        double a_ = (a), b_ = (b);                                               \
        if (fabs(a_ - b_) > (tol)) {                                             \
            fprintf(stderr, "%s:%d: %s = %g, expected %g +/- %g\n", __FILE__,    \
                    __LINE__, #a, a_, b_, (double)(tol));                        \
            exit(1);                                                             \
        }                                                                        \
    } while (0)

#define TEST_DONE(name) printf("%-22s %d checks ok\n", name, checks_run)
