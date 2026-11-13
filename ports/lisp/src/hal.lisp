;;; hal.lisp - Linux Hardware Abstraction Layer for SE Common Lisp
(in-package :se-lisp)

(require :sb-posix)
(require :asdf)

;;; POSIX Alien Definitions

(sb-alien:define-alien-type winsize
  (sb-alien:struct nil
    (ws-row (sb-alien:unsigned 16))
    (ws-col (sb-alien:unsigned 16))
    (ws-xpixel (sb-alien:unsigned 16))
    (ws-ypixel (sb-alien:unsigned 16))))

(sb-alien:define-alien-type pollfd
  (sb-alien:struct nil
    (fd (sb-alien:signed 32))
    (events (sb-alien:signed 16))
    (revents (sb-alien:signed 16))))

(sb-alien:define-alien-routine ("ioctl" c-ioctl) sb-alien:int
  (fd sb-alien:int)
  (request sb-alien:unsigned-long)
  (arg (* t)))

(sb-alien:define-alien-routine ("poll" c-poll) sb-alien:int
  (fds (* pollfd))
  (nfds sb-alien:unsigned-long)
  (timeout sb-alien:int))

(sb-alien:define-alien-routine ("read" c-read) sb-alien:long
  (fd sb-alien:int)
  (buf (* sb-alien:char))
  (count sb-alien:size-t))

(sb-alien:define-alien-routine ("write" c-write) sb-alien:long
  (fd sb-alien:int)
  (buf (* sb-alien:char))
  (count sb-alien:size-t))

;;; Console State

(defparameter *orig-termios* nil)
(defparameter *raw-mode-active* nil)
(defparameter *active-rows* 24)
(defparameter *active-cols* 80)
(defparameter *resize-pending* nil)

(defparameter *out-buf* (make-array 4096 :element-type 'character
                                         :fill-pointer 0
                                         :adjustable t))

(defparameter *key-buf* (make-array 256 :element-type '(unsigned-byte 8)
                                        :initial-element 0))
(defparameter *key-head* 0)
(defparameter *key-tail* 0)

;;; Terminal Raw Mode Management

(defun enable-raw-mode ()
  (when *raw-mode-active*
    (return-from enable-raw-mode t))
  (handler-case
      (let ((term (sb-posix:tcgetattr 0)))
        (setf *orig-termios* (sb-posix:tcgetattr 0))
        (let ((iflag (sb-posix:termios-iflag term))
              (oflag (sb-posix:termios-oflag term))
              (cflag (sb-posix:termios-cflag term))
              (lflag (sb-posix:termios-lflag term))
              (cc (sb-posix:termios-cc term)))
          (setf (sb-posix:termios-iflag term)
                (logand iflag (lognot (logior sb-posix:brkint
                                              sb-posix:icrnl
                                              sb-posix:inpck
                                              sb-posix:istrip
                                              sb-posix:ixon))))
          (setf (sb-posix:termios-oflag term)
                (logand oflag (lognot sb-posix:opost)))
          (setf (sb-posix:termios-cflag term)
                (logior cflag sb-posix:cs8))
          (setf (sb-posix:termios-lflag term)
                (logand lflag (lognot (logior sb-posix:echo
                                              sb-posix:icanon
                                              sb-posix:iexten
                                              sb-posix:isig))))
          (setf (aref cc sb-posix:vmin) 0)
          (setf (aref cc sb-posix:vtime) 1)
          (sb-posix:tcsetattr 0 sb-posix:tcsaflush term)
          (setf *raw-mode-active* t)
          t))
    (error () nil)))

(defun disable-raw-mode ()
  (when (and *raw-mode-active* *orig-termios*)
    (handler-case
        (sb-posix:tcsetattr 0 sb-posix:tcsaflush *orig-termios*)
      (error ()))
    (setf *raw-mode-active* nil)))

;;; Output Routines

(defun hal-console-flush ()
  (when (> (length *out-buf*) 0)
    (sb-alien:with-alien ((c-str (* sb-alien:char)
                                 (sb-alien:make-alien sb-alien:char
                                                      (length *out-buf*))))
      (loop for i from 0 below (length *out-buf*)
            do (setf (sb-alien:deref c-str i)
                     (char-code (char *out-buf* i))))
      (c-write 1 (sb-alien:alien-sap c-str) (length *out-buf*))
      (sb-alien:free-alien c-str))
    (setf (fill-pointer *out-buf*) 0)))

(defun hal-console-putc (ch)
  (vector-push-extend (if (characterp ch) ch (code-char ch)) *out-buf*)
  (when (>= (length *out-buf*) 4000)
    (hal-console-flush)))

(defun hal-console-puts (str)
  (loop for ch across str do
    (vector-push-extend ch *out-buf*))
  (when (>= (length *out-buf*) 4000)
    (hal-console-flush)))

(defun hal-console-locate (row col)
  (hal-console-puts (format nil "~C[~D;~DH" (code-char 27) row col)))

(defun hal-console-clear ()
  (hal-console-puts (format nil "~C[2J~C[H" (code-char 27) (code-char 27))))

(defun hal-console-clear-eol ()
  (hal-console-puts (format nil "~C[K" (code-char 27))))

(defun hal-console-set-attr (attr)
  (case attr
    (1 (hal-console-puts (format nil "~C[7m" (code-char 27))))
    (2 (hal-console-puts (format nil "~C[2m" (code-char 27))))
    (3 (hal-console-puts (format nil "~C[1m" (code-char 27))))
    (otherwise (hal-console-puts (format nil "~C[0m" (code-char 27))))))

(defun hal-console-set-cursor-vis (vis)
  (if (zerop vis)
      (hal-console-puts (format nil "~C[?25l" (code-char 27)))
      (hal-console-puts (format nil "~C[?25h" (code-char 27)))))

;;; Window Dimensions

(defun hal-console-get-native-size ()
  (sb-alien:with-alien ((ws winsize))
    (let ((rc (c-ioctl 1 #x5413 (sb-alien:alien-sap (sb-alien:addr ws))))
          (r 24)
          (c 80))
      (when (zerop rc)
        (let ((nr (sb-alien:slot ws 'ws-row))
              (nc (sb-alien:slot ws 'ws-col)))
          (when (>= nc 40) (setf c nc))
          (when (>= nr 10) (setf r nr))))
      (values r c))))

(defun hal-console-get-size (&optional screen-mode)
  (case screen-mode
    (0 (values 24 80))
    (1 (values 40 120))
    (otherwise (hal-console-get-native-size))))

(defun set-active-dims (rows cols)
  (setf *active-rows* rows
        *active-cols* cols))

(defun get-active-dims ()
  (values *active-rows* *active-cols*))

(defun get-active-dims-with-text ()
  (values *active-rows* *active-cols* (- *active-rows* 1)))

;;; Input Handling

(defun fill-raw-buf (timeout-ms)
  (when (< *key-head* *key-tail*)
    (return-from fill-raw-buf (- *key-tail* *key-head*)))
  (sb-alien:with-alien ((pfd pollfd))
    (setf (sb-alien:slot pfd 'fd) 0
          (sb-alien:slot pfd 'events) 1
          (sb-alien:slot pfd 'revents) 0)
    (let ((rc (c-poll (sb-alien:addr pfd) 1 timeout-ms)))
      (when (and (> rc 0)
                 (/= 0 (logand (sb-alien:slot pfd 'revents) 1)))
        (sb-alien:with-alien ((temp (* sb-alien:char)
                                    (sb-alien:make-alien sb-alien:char 256)))
          (let ((n (c-read 0 (sb-alien:alien-sap temp) 256)))
            (prog1
                (if (> n 0)
                    (progn
                      (loop for i from 0 below n do
                        (setf (aref *key-buf* i)
                              (sb-alien:deref temp i)))
                      (setf *key-head* 0
                            *key-tail* n)
                      n)
                    0)
              (sb-alien:free-alien temp))))))))

(defun get-raw-byte (timeout-ms)
  (when (< *key-head* *key-tail*)
    (let ((b (aref *key-buf* *key-head*)))
      (incf *key-head*)
      (return-from get-raw-byte b)))
  (let ((n (fill-raw-buf timeout-ms)))
    (if (and n (> n 0) (< *key-head* *key-tail*))
        (let ((b (aref *key-buf* *key-head*)))
          (incf *key-head*)
          b)
        -1)))

(defun unget-raw-byte (b)
  (when (>= b 0)
    (if (> *key-head* 0)
        (progn
          (decf *key-head*)
          (setf (aref *key-buf* *key-head*) b))
        (when (< *key-tail* (length *key-buf*))
          (loop for i from *key-tail* downto 1 do
            (setf (aref *key-buf* i) (aref *key-buf* (1- i))))
          (setf (aref *key-buf* 0) b)
          (incf *key-tail*)))))

(defun drain-csi-sequence ()
  (loop for i from 0 below 32 do
    (let ((b (get-raw-byte 25)))
      (when (< b 0) (return))
      (when (= b 27)
        (unget-raw-byte b)
        (return))
      (when (and (>= b #x40) (<= b #x7E))
        (return)))))

(defun hal-keyboard-get-key ()
  (hal-console-flush)
  (let ((b0 (get-raw-byte 50)))
    (when (< b0 0)
      (return-from hal-keyboard-get-key 0))
    (when (= b0 +key-bs-alt+)
      (return-from hal-keyboard-get-key +key-bs+))
    (when (= b0 10)
      (return-from hal-keyboard-get-key +key-enter+))
    (when (/= b0 +key-esc+)
      (return-from hal-keyboard-get-key b0))
    (let ((b1 (get-raw-byte 25)))
      (when (< b1 0)
        (return-from hal-keyboard-get-key +key-esc+))
      (when (or (= b1 (char-code #\<))
                (= b1 (char-code #\t))
                (= b1 (char-code #\T)))
        (return-from hal-keyboard-get-key +key-ctrl-t+))
      (when (or (= b1 (char-code #\>))
                (= b1 (char-code #\b))
                (= b1 (char-code #\B)))
        (return-from hal-keyboard-get-key +key-ctrl-g+))
      (cond
        ((= b1 (char-code #\[))
         (let ((b2 (get-raw-byte 25)))
           (when (< b2 0)
             (return-from hal-keyboard-get-key 0))
           (case (code-char b2)
             (#\A +key-up+)
             (#\a +key-shift-up+)
             (#\B +key-down+)
             (#\b +key-shift-down+)
             (#\C +key-right+)
             (#\c +key-shift-right+)
             (#\D +key-left+)
             (#\d +key-shift-left+)
             (#\H +key-home+)
             (#\F +key-end+)
             ((#\L #\@) +key-ins+)
             (#\I +key-pgup+)
             (#\G +key-pgdn+)
             (otherwise
              (if (or (and (>= b2 (char-code #\0))
                           (<= b2 (char-code #\9)))
                      (= b2 (char-code #\;)))
                  (let ((prefix 0)
                        (modifier 0)
                        (in-modifier nil))
                    (loop while (and (>= b2 0)
                                     (or (and (>= b2 (char-code #\0))
                                              (<= b2 (char-code #\9)))
                                         (= b2 (char-code #\;))))
                          do (if (= b2 (char-code #\;))
                                 (setf in-modifier t)
                                 (if (not in-modifier)
                                     (setf prefix
                                           (+ (* prefix 10)
                                              (- b2 (char-code #\0))))
                                     (setf modifier
                                           (+ (* modifier 10)
                                              (- b2 (char-code #\0))))))
                             (setf b2 (get-raw-byte 25)))
                    (when (< b2 0)
                      (return-from hal-keyboard-get-key 0))
                    (case (code-char b2)
                      (#\~
                       (case prefix
                         (1 (if (= modifier 5) +key-ctrl-t+ +key-home+))
                         (2 +key-ins+)
                         (3 +key-del+)
                         (4 (if (= modifier 5) +key-ctrl-g+ +key-end+))
                         (5 +key-pgup+)
                         (6 +key-pgdn+)
                         (7 +key-home+)
                         (8 +key-end+)
                         (otherwise 0)))
                      (#\^
                       (case prefix
                         (7 +key-ctrl-t+)
                         (8 +key-ctrl-g+)
                         (otherwise 0)))
                      ((#\A #\a)
                       (if (or (= modifier 2) (= prefix 2))
                           +key-shift-up+
                           +key-up+))
                      ((#\B #\b)
                       (if (or (= modifier 2) (= prefix 2))
                           +key-shift-down+
                           +key-down+))
                      ((#\C #\c)
                       (if (or (= modifier 2) (= prefix 2))
                           +key-shift-right+
                           +key-right+))
                      ((#\D #\d)
                       (if (or (= modifier 2) (= prefix 2))
                           +key-shift-left+
                           +key-left+))
                      ((#\L #\@) +key-ins+)
                      (#\I +key-pgup+)
                      (#\G +key-pgdn+)
                      (#\H (if (= modifier 5) +key-ctrl-t+ +key-home+))
                      (#\F (if (= modifier 5) +key-ctrl-g+ +key-end+))
                      (otherwise
                       (when (or (< b2 #x40) (> b2 #x7E))
                         (drain-csi-sequence))
                       0)))
                  (progn
                    (when (or (< b2 #x40) (> b2 #x7E))
                      (drain-csi-sequence))
                    0))))))
        ((= b1 (char-code #\O))
         (let ((b2 (get-raw-byte 25)))
           (when (< b2 0)
             (return-from hal-keyboard-get-key 0))
           (case (code-char b2)
             (#\A +key-up+)
             (#\a +key-shift-up+)
             (#\B +key-down+)
             (#\b +key-shift-down+)
             (#\C +key-right+)
             (#\c +key-shift-right+)
             (#\D +key-left+)
             (#\d +key-shift-left+)
             (#\H +key-home+)
             (#\F +key-end+)
             (otherwise 0))))
        (t
         (unget-raw-byte b1)
         +key-esc+)))))

(defun hal-keyboard-wait-key ()
  (loop
    (let ((k (hal-keyboard-get-key)))
      (when (> k 0)
        (return k)))))

(defun hal-keyboard-check-key ()
  (if (< *key-head* *key-tail*)
      1
      (let ((n (fill-raw-buf 0)))
        (if (and n (> n 0)) 1 0))))

;;; Initialization & Shutdown Lifecycle

(declaim (ftype (function () t) hal-console-shutdown))

(defun hal-console-init ()
  (enable-raw-mode)
  (hal-console-flush)
  (hal-console-set-attr +attr-normal+)
  (hal-console-set-cursor-vis 1)
  (hal-console-clear)
  (handler-case
      (progn
        (sb-sys:enable-interrupt sb-posix:sigwinch
          (lambda (sig code scp)
            (declare (ignore sig code scp))
            (setf *resize-pending* t)))
        (sb-sys:enable-interrupt sb-posix:sigint
          (lambda (sig code scp)
            (declare (ignore sig code scp))
            (hal-console-shutdown)
            (sb-ext:exit :code 0)))
        (sb-sys:enable-interrupt sb-posix:sigterm
          (lambda (sig code scp)
            (declare (ignore sig code scp))
            (hal-console-shutdown)
            (sb-ext:exit :code 0))))
    (error ())))

(defun hal-console-shutdown ()
  (hal-console-set-attr +attr-normal+)
  (hal-console-set-cursor-vis 1)
  (hal-console-clear)
  (hal-console-flush)
  (let ((msg (format nil "~C~CExiting SE. Returned to OS prompt.~C~C"
                     #\Return #\Newline #\Return #\Newline)))
    (sb-alien:with-alien ((c-str (* sb-alien:char)
                                 (sb-alien:make-alien sb-alien:char
                                                      (length msg))))
      (loop for i from 0 below (length msg)
            do (setf (sb-alien:deref c-str i)
                     (char-code (char msg i))))
      (c-write 1 (sb-alien:alien-sap c-str) (length msg))
      (sb-alien:free-alien c-str)))
  (disable-raw-mode))

;;; Filesystem Operations (Section 8.14)

(defun hal-fs-delete-file (path)
  "Delete a regular file from disk. Return t on success, nil on error."
  (handler-case
      (progn
        (sb-posix:unlink path)
        t)
    (error () nil)))

(defun hal-fs-delete-directory (path)
  "Delete an empty directory from disk. Return t on success, nil on error."
  (handler-case
      (progn
        (sb-posix:rmdir path)
        t)
    (error () nil)))

(defun hal-fs-rename (old-path new-path)
  "Rename a file or directory. Return t on success, nil on error."
  (handler-case
      (progn
        (sb-posix:rename old-path new-path)
        t)
    (error () nil)))

(defun hal-fs-copy-file (src-path dst-path)
  "Copy a file from src-path to dst-path. Return t on success, nil on error."
  (handler-case
      (progn
        (uiop:copy-file src-path dst-path)
        t)
    (error ()
      (ignore-errors (sb-posix:unlink dst-path))
      nil)))

(defun hal-fs-create-directory (path)
  "Create a new directory on disk. Return t on success, nil on error."
  (handler-case
      (progn
        (sb-posix:mkdir path #o755)
        t)
    (error () nil)))

