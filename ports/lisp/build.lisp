;;; build.lisp - Build script to compile se-lisp standalone binary
(in-package :cl-user)

(defvar *script-dir*
  (make-pathname :directory (pathname-directory *load-truename*)))

(defvar *src-dir*
  (merge-pathnames (make-pathname :directory '(:relative "src"))
                   *script-dir*))

(load (merge-pathnames "package.lisp" *src-dir*))
(load (merge-pathnames "types.lisp" *src-dir*))
(load (merge-pathnames "hal.lisp" *src-dir*))
(load (merge-pathnames "config.lisp" *src-dir*))
(load (merge-pathnames "buffer.lisp" *src-dir*))
(load (merge-pathnames "block.lisp" *src-dir*))
(load (merge-pathnames "render.lisp" *src-dir*))
(load (merge-pathnames "modal.lisp" *src-dir*))
(load (merge-pathnames "browser.lisp" *src-dir*))
(load (merge-pathnames "search.lisp" *src-dir*))
(load (merge-pathnames "beautify.lisp" *src-dir*))
(load (merge-pathnames "plugin.lisp" *src-dir*))
(load (merge-pathnames "editor.lisp" *src-dir*))
(load (merge-pathnames "main.lisp" *src-dir*))

(let ((target (merge-pathnames #p"../../se-lisp" *script-dir*)))
  (format t "==> Dumping executable ~A...~%" (namestring target))
  (sb-ext:save-lisp-and-die (namestring target)
                            :toplevel #'se-lisp:main
                            :executable t
                            :save-runtime-options t))
