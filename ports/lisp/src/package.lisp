;;; package.lisp - Package definition for SE Common Lisp profile
(in-package :cl-user)

(defpackage :se-lisp
  (:use :cl)
  (:export #:main
           #:*version*
           #:start-editor))
