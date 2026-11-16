! se_c_posix.f90 - C POSIX bindings and system calls via iso_c_binding
! Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.
module se_c_posix
  use iso_c_binding
  implicit none
  public

  type, bind(c) :: termios
    integer(c_int32_t) :: c_iflag
    integer(c_int32_t) :: c_oflag
    integer(c_int32_t) :: c_cflag
    integer(c_int32_t) :: c_lflag
    character(kind=c_char) :: c_line
    character(kind=c_char) :: c_cc(32)
    integer(c_int32_t) :: c_ispeed
    integer(c_int32_t) :: c_ospeed
  end type termios

  type, bind(c) :: winsize
    integer(c_int16_t) :: ws_row
    integer(c_int16_t) :: ws_col
    integer(c_int16_t) :: ws_xpixel
    integer(c_int16_t) :: ws_ypixel
  end type winsize

  type, bind(c) :: pollfd
    integer(c_int) :: fd
    integer(c_int16_t) :: events
    integer(c_int16_t) :: revents
  end type pollfd

  type, bind(c) :: dirent
    integer(c_int64_t) :: d_ino
    integer(c_int64_t) :: d_off
    integer(c_int16_t) :: d_reclen
    character(kind=c_char) :: d_type
    character(kind=c_char) :: d_name(256)
  end type dirent

  integer(c_int16_t), parameter :: POLLIN = 1_c_int16_t
  integer(c_int), parameter :: TCSANOW = 0_c_int
  integer(c_long), parameter :: TIOCGWINSZ = int(z'5413', c_long)

  ! termios flag constants
  integer(c_int32_t), parameter :: BRKINT_C = int(z'0002', c_int32_t)
  integer(c_int32_t), parameter :: ICRNL_C  = int(z'0100', c_int32_t)
  integer(c_int32_t), parameter :: INPCK_C  = int(z'0010', c_int32_t)
  integer(c_int32_t), parameter :: ISTRIP_C = int(z'0020', c_int32_t)
  integer(c_int32_t), parameter :: IXON_C   = int(z'0400', c_int32_t)
  integer(c_int32_t), parameter :: OPOST_C  = int(z'0001', c_int32_t)
  integer(c_int32_t), parameter :: CS8_C    = int(z'0030', c_int32_t)
  integer(c_int32_t), parameter :: ECHO_C   = int(z'0008', c_int32_t)
  integer(c_int32_t), parameter :: ICANON_C = int(z'0002', c_int32_t)
  integer(c_int32_t), parameter :: IEXTEN_C = int(z'8000', c_int32_t)
  integer(c_int32_t), parameter :: ISIG_C   = int(z'0001', c_int32_t)

  ! dlopen mode constants
  integer(c_int), parameter :: RTLD_LAZY   = 1_c_int
  integer(c_int), parameter :: RTLD_NOW    = 2_c_int
  integer(c_int), parameter :: RTLD_GLOBAL = 256_c_int
  integer(c_int), parameter :: RTLD_LOCAL  = 0_c_int

  interface
    function tcgetattr(fd, termios_p) bind(c, name="tcgetattr")
      import :: c_int, termios
      integer(c_int), value :: fd
      type(termios) :: termios_p
      integer(c_int) :: tcgetattr
    end function tcgetattr

    function tcsetattr(fd, action, termios_p) bind(c, name="tcsetattr")
      import :: c_int, termios
      integer(c_int), value :: fd
      integer(c_int), value :: action
      type(termios) :: termios_p
      integer(c_int) :: tcsetattr
    end function tcsetattr

    function ioctl_winsize(fd, request, argp) bind(c, name="ioctl")
      import :: c_int, c_long, winsize
      integer(c_int), value :: fd
      integer(c_long), value :: request
      type(winsize) :: argp
      integer(c_int) :: ioctl_winsize
    end function ioctl_winsize

    function poll(fds, nfds, timeout) bind(c, name="poll")
      import :: c_int, c_long, pollfd
      type(pollfd) :: fds
      integer(c_long), value :: nfds
      integer(c_int), value :: timeout
      integer(c_int) :: poll
    end function poll

    function c_read(fd, buf, count) bind(c, name="read")
      import :: c_int, c_size_t, c_ptr
      integer(c_int), value :: fd
      type(c_ptr), value :: buf
      integer(c_size_t), value :: count
      integer(c_size_t) :: c_read
    end function c_read

    function c_write(fd, buf, count) bind(c, name="write")
      import :: c_int, c_size_t, c_ptr
      integer(c_int), value :: fd
      type(c_ptr), value :: buf
      integer(c_size_t), value :: count
      integer(c_size_t) :: c_write
    end function c_write

    function c_isatty(fd) bind(c, name="isatty")
      import :: c_int
      integer(c_int), value :: fd
      integer(c_int) :: c_isatty
    end function c_isatty

    function opendir(name) bind(c, name="opendir")
      import :: c_char, c_ptr
      character(kind=c_char) :: name(*)
      type(c_ptr) :: opendir
    end function opendir

    function readdir(dirp) bind(c, name="readdir")
      import :: c_ptr
      type(c_ptr), value :: dirp
      type(c_ptr) :: readdir
    end function readdir

    function closedir(dirp) bind(c, name="closedir")
      import :: c_ptr, c_int
      type(c_ptr), value :: dirp
      integer(c_int) :: closedir
    end function closedir

    function c_getcwd(buf, size) bind(c, name="getcwd")
      import :: c_char, c_size_t, c_ptr
      character(kind=c_char) :: buf(*)
      integer(c_size_t), value :: size
      type(c_ptr) :: c_getcwd
    end function c_getcwd

    function c_chdir(path) bind(c, name="chdir")
      import :: c_char, c_int
      character(kind=c_char) :: path(*)
      integer(c_int) :: c_chdir
    end function c_chdir

    function c_unlink(path) bind(c, name="unlink")
      import :: c_char, c_int
      character(kind=c_char) :: path(*)
      integer(c_int) :: c_unlink
    end function c_unlink

    function c_rename(oldpath, newpath) bind(c, name="rename")
      import :: c_char, c_int
      character(kind=c_char) :: oldpath(*)
      character(kind=c_char) :: newpath(*)
      integer(c_int) :: c_rename
    end function c_rename

    function c_rmdir(path) bind(c, name="rmdir")
      import :: c_char, c_int
      character(kind=c_char) :: path(*)
      integer(c_int) :: c_rmdir
    end function c_rmdir

    function c_mkdir(path, mode) bind(c, name="mkdir")
      import :: c_char, c_int
      character(kind=c_char) :: path(*)
      integer(c_int), value :: mode
      integer(c_int) :: c_mkdir
    end function c_mkdir

    subroutine c_usleep(usec) bind(c, name="usleep")
      import :: c_int32_t
      integer(c_int32_t), value :: usec
    end subroutine c_usleep

    subroutine c_exit(status) bind(c, name="exit")
      import :: c_int
      integer(c_int), value :: status
    end subroutine c_exit

    function dlopen(filename, flags) bind(c, name="dlopen")
      import :: c_char, c_int, c_ptr
      character(kind=c_char) :: filename(*)
      integer(c_int), value :: flags
      type(c_ptr) :: dlopen
    end function dlopen

    function dlsym(handle, symbol) bind(c, name="dlsym")
      import :: c_char, c_ptr, c_funptr
      type(c_ptr), value :: handle
      character(kind=c_char) :: symbol(*)
      type(c_funptr) :: dlsym
    end function dlsym

    function dlclose(handle) bind(c, name="dlclose")
      import :: c_ptr, c_int
      type(c_ptr), value :: handle
      integer(c_int) :: dlclose
    end function dlclose

    function dlerror() bind(c, name="dlerror")
      import :: c_ptr
      type(c_ptr) :: dlerror
    end function dlerror
  end interface
end module se_c_posix
