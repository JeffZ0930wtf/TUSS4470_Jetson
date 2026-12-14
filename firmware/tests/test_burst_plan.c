#include <stdint.h>
#include <msp430.h>

#include "usac_burst_plan.h"

#define CHECK(condition) do { if (!(condition)) return __LINE__; } while (0)

static int test_all_io_modes_are_finite_and_explicit(void)
{
    usac_burst_plan_t plan;

    CHECK(usac_burst_plan_build(0u, 1u, 50u, 1000ul, &plan) == 1u);
    CHECK(plan.action_flags ==
        (USAC_BURST_USE_CMD_TRIGGER | USAC_BURST_USE_IO2_TIMER));
    CHECK(usac_burst_plan_build(1u, 2u, 50u, 1000ul, &plan) == 1u);
    CHECK(plan.action_flags ==
        (USAC_BURST_USE_IO1_ENABLE | USAC_BURST_USE_IO2_TIMER));
    CHECK(usac_burst_plan_build(2u, 63u, 24u, 2000ul, &plan) == 1u);
    CHECK((plan.action_flags & USAC_BURST_NONOVERLAP) != 0u);
    CHECK(plan.io1_fall_tick == 11u && plan.io2_rise_tick == 13u);
    CHECK(plan.timer_periods == 63u);
    CHECK(usac_burst_plan_build(3u, 1u, 800u, 2000ul, &plan) == 1u);
    CHECK(plan.action_flags == USAC_BURST_USE_IO2_TIMER);
    return 0;
}

/* Replay the CCR2 updates even if the CPU services no period interrupts.
 * Include the first fall, the closing fall and two further timer rollovers. */
static int test_clocked_edges(uint8_t mode, uint8_t pulses, uint16_t period)
{
    usac_burst_plan_t plan;
    uint16_t compare;
    uint8_t cycle;
    uint8_t falls = 0u;

    CHECK(usac_burst_plan_build(mode, pulses, period, 60000ul, &plan));
    CHECK(plan.pulse_count == pulses);
    CHECK(plan.timer_periods == pulses + 1u);
    compare = plan.io2_compare[0];
    for (cycle = 0u; cycle < plan.timer_periods + 2u; ++cycle) {
        if (compare < period) {
            CHECK(falls < plan.timer_periods);
            CHECK(cycle == falls);
            CHECK(compare == period / 2u);
            compare = plan.io2_compare[falls++];
        }
    }
    CHECK(falls == pulses + 1u);
    CHECK(compare == USAC_IO2_NO_COMPARE);
    return 0;
}

static int test_unsafe_or_nonfinite_requests_are_rejected(void)
{
    usac_burst_plan_t plan;

    CHECK(usac_burst_plan_build(4u, 1u, 50u, 1000ul, &plan) == 0u);
    CHECK(usac_burst_plan_build(3u, 0u, 50u, 1000ul, &plan) == 0u);
    CHECK(usac_burst_plan_build(3u, 64u, 50u, 10000ul, &plan) == 0u);
    CHECK(usac_burst_plan_build(3u, 1u, 23u, 1000ul, &plan) == 0u);
    CHECK(usac_burst_plan_build(3u, 1u, 801u, 1000ul, &plan) == 0u);
    CHECK(usac_burst_plan_build(3u, 2u, 50u, 100ul, &plan) == 0u);
    /* Clocked modes need the closing fall and return to idle after N periods.
     * Mode 2 retains its separate, complementary N-period sequence. */
    CHECK(usac_burst_plan_build(3u, 2u, 50u, 101ul, &plan) == 0u);
    CHECK(usac_burst_plan_build(3u, 2u, 50u, 150ul, &plan) == 0u);
    CHECK(usac_burst_plan_build(3u, 2u, 50u, 151ul, &plan) == 1u);
    CHECK(usac_burst_plan_build(2u, 2u, 50u, 101ul, &plan) == 1u);
    return 0;
}

volatile int g_usac_test_result = -1;
void __attribute__((noinline)) usac_test_complete(void)
{
    __no_operation();
    for (;;) {
    }
}

int main(void)
{
    uint8_t pulses;
    int result = test_all_io_modes_are_finite_and_explicit();
    if (result == 0) {
        result = test_unsafe_or_nonfinite_requests_are_rejected();
    }
    for (pulses = 1u; (result == 0) && (pulses <= 63u); ++pulses) {
        result = test_clocked_edges(3u, pulses, 50u);
    }
    if (result == 0) result = test_clocked_edges(0u, 1u, 24u);
    if (result == 0) result = test_clocked_edges(1u, 2u, 51u);
    if (result == 0) result = test_clocked_edges(3u, 63u, 800u);
    g_usac_test_result = result;
    usac_test_complete();
    return 0;
}
