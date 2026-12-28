CC = /usr/bin/clang
CFLAGS = -std=c17 -D_DARWIN_C_SOURCE -Wall -Wextra -Werror -O2 -fvisibility=hidden
BIN = .build/ane-exporter
.PHONY: all test dashboards
all: $(BIN)
$(BIN): src/http.c src/sampler.c src/sampler.h src/thermal.m
	mkdir -p .build
	$(CC) $(CFLAGS) src/http.c src/sampler.c src/thermal.m -framework CoreFoundation -framework Foundation -o $@
test: $(BIN)
	python3 -m unittest discover -s tests -v
dashboards:
	python3 monitoring/dashboards.py
