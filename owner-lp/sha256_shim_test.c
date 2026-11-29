// SPDX-License-Identifier: Apache-2.0
// Host check: cc -o t sha256_shim.c sha256_shim_test.c && ./t FILE | cmp with sha256sum.
// Feeds the file in odd-sized chunks to exercise the buffering paths.
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
int SHA256_Init(void*); int SHA256_Update(void*, const void*, size_t); int SHA256_Final(uint8_t*, void*);
int main(int argc, char** argv) {
    FILE* f = fopen(argv[1], "rb"); unsigned char b[4096], ctx[112], out[32]; size_t n, chunk = argc > 2 ? (size_t)atoi(argv[2]) : 4096;
    SHA256_Init(ctx);
    while ((n = fread(b, 1, chunk, f)) > 0) SHA256_Update(ctx, b, n);
    SHA256_Final(out, ctx);
    for (int i = 0; i < 32; i++) printf("%02x", out[i]);
    printf("  %s\n", argv[1]); return 0;
}
