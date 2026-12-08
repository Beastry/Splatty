#include "splatty_zlib.h"

#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <zlib.h>

static int write_all(int fd, const unsigned char *buf, size_t len) {
    size_t off = 0;
    while (off < len) {
        ssize_t n = write(fd, buf + off, len - off);
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        if (n == 0) return -1;
        off += (size_t)n;
    }
    return 0;
}

static int read_exact(int fd, unsigned char *buf, size_t len) {
    size_t off = 0;
    while (off < len) {
        ssize_t n = read(fd, buf + off, len - off);
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        if (n == 0) return -1;
        off += (size_t)n;
    }
    return 0;
}

int splatty_inflate_raw_fd(int in_fd, uint64_t compressed_len, int out_fd,
                           uint64_t max_out, uint32_t *crc_out, uint64_t *size_out) {
    z_stream strm;
    unsigned char inbuf[16384];
    unsigned char outbuf[16384];
    uint64_t left = compressed_len;
    uint64_t produced = 0;
    uLong crc = crc32(0L, Z_NULL, 0);
    int ret = Z_OK;

    memset(&strm, 0, sizeof(strm));
    if (inflateInit2(&strm, -MAX_WBITS) != Z_OK) return 1;

    while (ret != Z_STREAM_END) {
        if (strm.avail_in == 0) {
            size_t chunk;
            ssize_t n;
            if (left == 0) {
                inflateEnd(&strm);
                return 1;
            }
            chunk = sizeof inbuf;
            if ((uint64_t)chunk > left) chunk = (size_t)left;
            do {
                n = read(in_fd, inbuf, chunk);
            } while (n < 0 && errno == EINTR);
            if (n <= 0) {
                inflateEnd(&strm);
                return 3;
            }
            strm.next_in = inbuf;
            strm.avail_in = (uInt)n;
            left -= (uint64_t)n;
        }

        strm.next_out = outbuf;
        strm.avail_out = (uInt)sizeof outbuf;
        ret = inflate(&strm, Z_NO_FLUSH);
        if (ret != Z_OK && ret != Z_STREAM_END && ret != Z_BUF_ERROR) {
            inflateEnd(&strm);
            return 1;
        }

        {
            size_t have = sizeof outbuf - strm.avail_out;
            if (have > 0) {
                if (produced > max_out || have > max_out - produced) {
                    inflateEnd(&strm);
                    return 2;
                }
                if (write_all(out_fd, outbuf, have) != 0) {
                    inflateEnd(&strm);
                    return 4;
                }
                crc = crc32(crc, outbuf, (uInt)have);
                produced += (uint64_t)have;
            } else if (ret == Z_BUF_ERROR && strm.avail_in == 0 && left == 0) {
                inflateEnd(&strm);
                return 1;
            }
        }
    }

    inflateEnd(&strm);
    if (left != 0 || strm.avail_in != 0) return 1;
    if (crc_out) *crc_out = (uint32_t)crc;
    if (size_out) *size_out = produced;
    return 0;
}

uint32_t splatty_crc32(uint32_t crc, const uint8_t *bytes, size_t length) {
    uLong c = crc;
    if (bytes == NULL || length == 0) return crc;
    while (length > 0) {
        uInt chunk = length > (1u << 20) ? (1u << 20) : (uInt)length;
        c = crc32(c, bytes, chunk);
        bytes += chunk;
        length -= chunk;
    }
    return (uint32_t)c;
}

int splatty_deflate_raw_fd(int in_fd, uint64_t in_len, int out_fd, uint64_t *compressed_out) {
    /* Fixture helper. Real imports inflate; they do not deflate. */
    const uint64_t cap = 32ull << 20;
    unsigned char *src;
    unsigned char *dst;
    z_stream strm;
    uLong bound;
    int ret;

    if (in_len > cap) return 2;
    src = (unsigned char *)malloc(in_len ? (size_t)in_len : 1);
    if (!src) return 4;
    if (in_len > 0 && read_exact(in_fd, src, (size_t)in_len) != 0) {
        free(src);
        return 3;
    }

    memset(&strm, 0, sizeof(strm));
    if (deflateInit2(&strm, Z_DEFAULT_COMPRESSION, Z_DEFLATED, -MAX_WBITS, 8, Z_DEFAULT_STRATEGY) != Z_OK) {
        free(src);
        return 1;
    }
    bound = deflateBound(&strm, (uLong)in_len);
    dst = (unsigned char *)malloc(bound ? bound : 1);
    if (!dst) {
        deflateEnd(&strm);
        free(src);
        return 4;
    }
    strm.next_in = src;
    strm.avail_in = (uInt)in_len;
    strm.next_out = dst;
    strm.avail_out = (uInt)bound;
    ret = deflate(&strm, Z_FINISH);
    if (ret != Z_STREAM_END) {
        deflateEnd(&strm);
        free(src);
        free(dst);
        return 1;
    }
    if (write_all(out_fd, dst, strm.total_out) != 0) {
        deflateEnd(&strm);
        free(src);
        free(dst);
        return 4;
    }
    if (compressed_out) *compressed_out = strm.total_out;
    deflateEnd(&strm);
    free(src);
    free(dst);
    return 0;
}
