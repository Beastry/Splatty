#ifndef SPLATTY_ZLIB_H
#define SPLATTY_ZLIB_H

#include <stddef.h>
#include <stdint.h>

/* ZIP method 8 is raw DEFLATE (no zlib wrapper).
   Returns 0 on success.
   1 inflate failed or the stream did not end with the declared input.
   2 output would pass max_out.
   3 short read.
   4 short write.
   crc_out is the ZIP CRC-32 of the bytes written. size_out is that byte count. */
int splatty_inflate_raw_fd(int in_fd, uint64_t compressed_len, int out_fd,
                           uint64_t max_out, uint32_t *crc_out, uint64_t *size_out);

/* Running ZIP/ISO CRC-32. Pass 0 to start. A zero length returns crc unchanged. */
uint32_t splatty_crc32(uint32_t crc, const uint8_t *bytes, size_t length);

/* Raw DEFLATE for fixtures. in_len is capped (see the .c file). Returns 0 on success.
   compressed_out is the number of bytes written to out_fd. */
int splatty_deflate_raw_fd(int in_fd, uint64_t in_len, int out_fd, uint64_t *compressed_out);

#endif
