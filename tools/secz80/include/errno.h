/*
 * errno.h - Standard Error Numbers for SECZ80 LIBC.LIB
 */
#ifndef _CZ80_ERRNO_H
#define _CZ80_ERRNO_H

extern int errno;

#define EPERM   1
#define ENOENT  2
#define EIO     5
#define EBADF   9
#define ENOMEM  12
#define EACCES  13
#define EEXIST  17
#define EINVAL  22
#define EMFILE  24
#define ENOSPC  28
#define ERANGE  34

#endif
