/*
 * unistd.h - Low-Level POSIX/CP/M File Descriptor I/O for SECZ80 LIBC.LIB
 */
#ifndef _CZ80_UNISTD_H
#define _CZ80_UNISTD_H

#ifndef SEEK_SET
#define SEEK_SET 0
#define SEEK_CUR 1
#define SEEK_END 2
#endif

#define STDIN_FILENO  0
#define STDOUT_FILENO 1
#define STDERR_FILENO 2

int  close(int fd);
int  read(int fd, void *buf, unsigned int count);
int  write(int fd, const void *buf, unsigned int count);
long lseek(int fd, long offset, int whence);
int  unlink(const char *path);

#endif
