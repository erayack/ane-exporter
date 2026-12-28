#pragma once
#include <stdbool.h>
#include <stddef.h>

#define METRIC_CAPACITY 16384
double monotonic_now(void);
int thermal_state(void);
bool sampler_init(void);
bool sample(void);
size_t render(char *out, size_t capacity);
