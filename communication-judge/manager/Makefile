# 通信题评测器构建
CXX      ?= g++
CXXFLAGS ?= -O2 -std=c++17 -Wall -Wextra -Wno-unused-parameter

BIN_DIR  := ../bin
JUDGE    := $(BIN_DIR)/judge

.PHONY: all clean

all: $(JUDGE)

$(JUDGE): judge.cpp protocol.hpp checkerlib.hpp
	@mkdir -p $(BIN_DIR)
	$(CXX) $(CXXFLAGS) -o $@ judge.cpp

clean:
	rm -rf $(BIN_DIR)
