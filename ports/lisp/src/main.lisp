;;; main.lisp - Entry point for SE Screen Editor (Common Lisp profile)
(in-package :se-lisp)

(defparameter *version* "1.2.1")

(defun print-usage ()
  (format t "Usage: se-lisp [options] [filename]~%")
  (format t "SE Screen Editor - Linux Native Common Lisp Profile (se-lisp)~%")
  (format t "Options:~%")
  (format t "  -h, --help     Display this help screen~%")
  (format t "  -v, --version  Display version information~%"))

(defun print-version ()
  (format t "SE Screen Editor v~A (Common Lisp / SBCL)~%" *version*))

(defun main ()
  (let ((args (rest sb-ext:*posix-argv*)))
    (cond
      ((or (member "--help" args :test #'string=)
           (member "-h" args :test #'string=))
       (print-usage)
       (sb-ext:exit :code 0))
      ((or (member "--version" args :test #'string=)
           (member "-v" args :test #'string=))
       (print-version)
       (sb-ext:exit :code 0))
      (t
       (print-usage)
       (sb-ext:exit :code 0)))))
