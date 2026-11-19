;;; config.lisp - Configuration state and SE.CFG persistence
(in-package :se-lisp)

(defparameter *se-version-str* "v1.2.2")
(defparameter *config-filename* "SE.CFG")

;;; Configuration parameters with canonical defaults
(defparameter *screen-mode* +mode-80x24+)
(defparameter *tab-width* 8)
(defparameter *lines-mode* 0)         ; 0 = 16k, 1 = 32k
(defparameter *ramdrive-mode* 1)      ; 0 = overwrite, 1 = protected, etc.
(defparameter *plugin-mode* 0)        ; 0 = autoload, 1 = on-demand, 2 = dis
(defparameter *auto-indent* 1)        ; 1 = on, 0 = off
(defparameter *config-loaded* nil)

(defun config-init-defaults ()
  (setf *screen-mode* +mode-80x24+
        *tab-width* 8
        *lines-mode* 0
        *ramdrive-mode* 1
        *plugin-mode* 0
        *auto-indent* 1
        *config-loaded* nil))

(defun trim-whitespace (str)
  (string-trim '(#\Space #\Tab #\Return #\Newline) str))

(defun parse-config-line (line)
  (let ((trimmed (trim-whitespace line)))
    (when (or (zerop (length trimmed))
              (char= (char trimmed 0) #\#)
              (char= (char trimmed 0) #\;))
      (return-from parse-config-line nil))
    (let ((eq-pos (position #\= trimmed)))
      (when eq-pos
        (let ((key (string-upcase (trim-whitespace
                                    (subseq trimmed 0 eq-pos))))
              (val (string-upcase (trim-whitespace
                                    (subseq trimmed (1+ eq-pos))))))
          (cond
            ((or (string= key "SCREEN") (string= key "GEOMETRY"))
             (cond
               ((or (string= val "80X24") (string= val "0"))
                (setf *screen-mode* +mode-80x24+))
               ((or (string= val "120X40") (string= val "1"))
                (setf *screen-mode* +mode-120x40+))
               ((or (string= val "NATIVE") (string= val "2"))
                (setf *screen-mode* +mode-native+))))
            ((or (string= key "TAB") (string= key "TABS")
                 (string= key "TAB_WIDTH"))
             (let ((n (parse-integer val :junk-allowed t)))
               (when n
                 (if (<= n 4)
                     (setf *tab-width* 4)
                     (setf *tab-width* 8)))))
            ((or (string= key "LINES") (string= key "MAX_LINES"))
             (cond
               ((or (string= val "16K") (string= val "16384") (string= val "0"))
                (setf *lines-mode* 0))
               ((or (string= val "32K") (string= val "32768") (string= val "1"))
                (setf *lines-mode* 1))))
            ((string= key "RAMDRIVE")
             (cond
               ((or (string= val "OVERWRITE") (string= val "OVR")
                    (string= val "0"))
                (setf *ramdrive-mode* 0))
               ((or (string= val "PROTECT") (string= val "PROTECTED")
                    (string= val "PRESERVE") (string= val "PROT")
                    (string= val "1"))
                (setf *ramdrive-mode* 1))
               ((or (string= val "HIBERNATE") (string= val "HIB")
                    (string= val "2"))
                (setf *ramdrive-mode* 2))
               ((or (string= val "DISABLE") (string= val "DISABLED")
                    (string= val "NONE") (string= val "OFF")
                    (string= val "3"))
                (setf *ramdrive-mode* 3))))
            ((or (string= key "PLUGIN") (string= key "PLUGINS"))
             (cond
               ((or (string= val "AUTOLOAD") (string= val "AUTO")
                    (string= val "0"))
                (setf *plugin-mode* 0))
               ((or (string= val "ONDEMAND") (string= val "DEMAND")
                    (string= val "1"))
                (setf *plugin-mode* 1))
               ((or (string= val "DISABLED") (string= val "DISABLE")
                    (string= val "OFF") (string= val "2"))
                (setf *plugin-mode* 2))))
            ((string= key "AUTO_INDENT")
             (cond
               ((or (string= val "1") (string= val "ON") (string= val "TRUE"))
                (setf *auto-indent* 1))
               (t
                (setf *auto-indent* 0))))))))))

(defun config-load-file (path)
  (handler-case
      (with-open-file (stream path :direction :input
                                   :if-does-not-exist nil)
        (when stream
          (loop for line = (read-line stream nil nil)
                while line do
                  (parse-config-line line))
          (setf *config-loaded* t)
          0))
    (error () -1)))

(defun config-load ()
  (let ((home (sb-ext:posix-getenv "HOME")))
    (if (and home (probe-file (format nil "~A/~A" home *config-filename*)))
        (config-load-file (format nil "~A/~A" home *config-filename*))
        (if (probe-file *config-filename*)
            (config-load-file *config-filename*)
            -1))))

(defun config-save ()
  (let ((screen-str (case *screen-mode*
                      (0 "80x24")
                      (1 "120x40")
                      (otherwise "native")))
        (ram-str (case *ramdrive-mode*
                   (0 "OVERWRITE")
                   (2 "HIBERNATE")
                   (3 "DISABLED")
                   (otherwise "PROTECT")))
        (plug-str (case *plugin-mode*
                    (1 "ONDEMAND")
                    (2 "DISABLED")
                    (otherwise "AUTOLOAD"))))
    (handler-case
        (with-open-file (stream *config-filename*
                                :direction :output
                                :if-exists :supersede
                                :if-does-not-exist :create)
          (format stream "# SE Configuration File~%")
          (format stream "SCREEN=~A~%" screen-str)
          (format stream "TAB=~D~%" *tab-width*)
          (format stream "LINES=~A~%" (if (zerop *lines-mode*) "16K" "32K"))
          (format stream "RAMDRIVE=~A~%" ram-str)
          (format stream "PLUGIN=~A~%" plug-str)
          (format stream "AUTO_INDENT=~D~%" *auto-indent*)
          0)
      (error () -1))))
