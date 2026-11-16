;;; buffer.lisp - Document line buffer and cursor coordinate mechanics
(in-package :se-lisp)

(defparameter *lines* (make-array 1 :element-type 'string
                                    :initial-element ""
                                    :adjustable t
                                    :fill-pointer 1))

(defparameter *cur-row* 0)
(defparameter *cur-col* 0)
(defparameter *view-top-row* 0)
(defparameter *view-left-col* 0)
(defparameter *target-vis-col* 0)

(defparameter *active-line-buf* (make-array 0 :element-type 'character
                                              :adjustable t
                                              :fill-pointer 0))
(defparameter *active-line-row* -1)
(defparameter *active-line-dirty* nil)

(defparameter *file-modified* 0)
(defparameter *current-filename* "")
(defparameter *file-format* +fmt-linux+)
(defparameter *insert-mode* 1)
(defparameter *is-loading* 0)

(defun get-total-lines ()
  (length *lines*))

(defun pack-line (row)
  (when (and (= row *active-line-row*)
             *active-line-dirty*
             (>= row 0)
             (< row (length *lines*)))
    (setf (aref *lines* row) (copy-seq *active-line-buf*))
    (setf *active-line-dirty* nil)))

(defun unpack-line (row)
  (when (/= row *active-line-row*)
    (when (>= *active-line-row* 0)
      (pack-line *active-line-row*))
    (if (and (>= row 0) (< row (length *lines*)))
        (let ((src (aref *lines* row)))
          (setf (fill-pointer *active-line-buf*) 0)
          (loop for ch across src do
            (vector-push-extend ch *active-line-buf*))
          (setf *active-line-row* row
                *active-line-dirty* nil))
        (progn
          (setf (fill-pointer *active-line-buf*) 0
                *active-line-row* -1
                *active-line-dirty* nil)))))

(defun get-line-string (row)
  (if (and (= row *active-line-row*) (>= row 0))
      (copy-seq *active-line-buf*)
      (if (and (>= row 0) (< row (length *lines*)))
          (aref *lines* row)
          "")))

(defun get-line-len (row)
  (if (and (= row *active-line-row*) (>= row 0))
      (length *active-line-buf*)
      (if (and (>= row 0) (< row (length *lines*)))
          (length (aref *lines* row))
          0)))

(defun buffer-reset-empty ()
  (setf *lines* (make-array 1 :element-type 'string
                              :initial-element ""
                              :adjustable t
                              :fill-pointer 1)
        *cur-row* 0
        *cur-col* 0
        *view-top-row* 0
        *view-left-col* 0
        *target-vis-col* 0
        *active-line-row* -1
        *active-line-dirty* nil
        *file-modified* 0
        *current-filename* ""
        *file-format* +fmt-linux+
        *insert-mode* 1
        *is-loading* 0)
  (unpack-line 0))

(defun buffer-store-line (row str)
  (when (and (>= row 0) (< row (length *lines*)))
    (pack-line *cur-row*)
    (let ((s (if (> (length str) +max-line-chars+)
                 (subseq str 0 +max-line-chars+)
                 str)))
      (setf (aref *lines* row) s
            *file-modified* 1)
      (when (= row *cur-row*)
        (setf *active-line-row* -1)
        (unpack-line row))
      0)))

(defun buffer-insert-line (row str)
  (when (and (>= row 0) (<= row (length *lines*)))
    (pack-line *cur-row*)
    (let ((s (if (> (length str) +max-line-chars+)
                 (subseq str 0 +max-line-chars+)
                 str))
          (new-vec (make-array (1+ (length *lines*))
                               :element-type 'string
                               :initial-element ""
                               :adjustable t
                               :fill-pointer 0)))
      (loop for r from 0 below row do
        (vector-push-extend (aref *lines* r) new-vec))
      (vector-push-extend s new-vec)
      (loop for r from row below (length *lines*) do
        (vector-push-extend (aref *lines* r) new-vec))
      (setf *lines* new-vec
            *file-modified* 1)
      (when (>= *cur-row* row)
        (incf *cur-row*))
      (setf *active-line-row* -1)
      (unpack-line *cur-row*)
      0)))

(defun buffer-delete-line (row)
  (when (and (>= row 0) (< row (length *lines*)))
    (pack-line *cur-row*)
    (if (<= (length *lines*) 1)
        (progn
          (setf (aref *lines* 0) ""
                *cur-row* 0
                *cur-col* 0
                *active-line-row* -1)
          (unpack-line 0))
        (let ((new-vec (make-array (1- (length *lines*))
                                   :element-type 'string
                                   :initial-element ""
                                   :adjustable t
                                   :fill-pointer 0)))
          (loop for r from 0 below (length *lines*) do
            (unless (= r row)
              (vector-push-extend (aref *lines* r) new-vec)))
          (setf *lines* new-vec)
          (when (>= *cur-row* (length *lines*))
            (setf *cur-row* (1- (length *lines*))))
          (setf *active-line-row* -1)
          (unpack-line *cur-row*)))
    (setf *file-modified* 1)
    0))

(defun calc-visual-col ()
  (let ((line-str (get-line-string *cur-row*))
        (vis 0)
        (tw (if (zerop *tab-width*) 8 *tab-width*)))
    (loop for i from 0 below (min *cur-col* (length line-str)) do
      (let ((ch (char line-str i)))
        (if (char= ch #\Tab)
            (incf vis (- tw (mod vis tw)))
            (incf vis 1))))
    vis))

(defun col-from-visual-col (row target-vis)
  (let ((line-str (get-line-string row))
        (vis 0)
        (tw (if (zerop *tab-width*) 8 *tab-width*)))
    (loop for i from 0 below (length line-str) do
      (when (>= vis target-vis)
        (return-from col-from-visual-col i))
      (let ((ch (char line-str i)))
        (if (char= ch #\Tab)
            (incf vis (- tw (mod vis tw)))
            (incf vis 1))))
    (length line-str)))

(defun adjust-col-to-target ()
  (setf *cur-col* (col-from-visual-col *cur-row* *target-vis-col*)))

(defun update-horizontal-pan ()
  (multiple-value-bind (active-rows active-cols) (get-active-dims)
    (declare (ignore active-rows))
    (let* ((cols active-cols)
           (pan-step 40)
           (vis-col (calc-visual-col))
           (old-pan *view-left-col*)
           (view-right (+ *view-left-col* cols)))
      (when (and (= vis-col (1- view-right))
                 (< *cur-col* (length *active-line-buf*))
                 (< (1+ *cur-col*) (length *active-line-buf*)))
        (incf *view-left-col* pan-step)
        (setf view-right (+ *view-left-col* cols)))
      (loop while (>= vis-col view-right) do
        (incf *view-left-col* pan-step)
        (setf view-right (+ *view-left-col* cols)))
      (when (> (+ *view-left-col* cols) +max-line-chars+)
        (if (> +max-line-chars+ cols)
            (setf *view-left-col* (- +max-line-chars+ cols))
            (setf *view-left-col* 0)))
      (when (and (> *view-left-col* 0) (<= vis-col *view-left-col*))
        (if (> vis-col 0)
            (setf *view-left-col* (* (floor (1- vis-col) pan-step) pan-step))
            (setf *view-left-col* 0)))
      (if (/= old-pan *view-left-col*) 1 0))))

;;; File I/O Functions

(defun resolve-cpm-path (path)
  (if (or (null path) (zerop (length path)))
      ""
      (let ((p path))
        (when (and (>= (length p) 2)
                   (char= (char p 1) #\:)
                   (not (probe-file p)))
          (setf p (subseq p 2)))
        (when (and (>= (length p) 2)
                   (char= (char p 1) #\:)
                   (not (probe-file p)))
          (setf p (subseq p 2)))
        (when (and (>= (length p) 3)
                   (char= (char p 2) #\:)
                   (not (probe-file p)))
          (setf p (subseq p 3)))
        p)))

(defun case-insensitive-resolve (path)
  (if (or (null path) (zerop (length path)))
      ""
      (let ((clean (resolve-cpm-path path)))
        (when (probe-file clean)
          (return-from case-insensitive-resolve clean))
        (let* ((slash-pos (position #\/ clean :from-end t))
               (dir-str (if slash-pos (subseq clean 0 (1+ slash-pos)) "./"))
               (base-str (if slash-pos (subseq clean (1+ slash-pos)) clean)))
          (handler-case
              (let ((entries (directory (merge-pathnames "*.*" dir-str))))
                (dolist (e entries)
                  (let ((fn (file-namestring e)))
                    (when (string-equal fn base-str)
                      (return-from case-insensitive-resolve
                        (if slash-pos
                            (format nil "~A~A"
                                    (subseq clean 0 (1+ slash-pos)) fn)
                            fn))))))
            (error ()))
          clean))))

(defun file-load (path)
  (let ((real-path (case-insensitive-resolve path)))
    (handler-case
        (progn
          (setf *is-loading* 1)
          (with-open-file (stream real-path :direction :input
                                            :element-type '(unsigned-byte 8)
                                            :if-does-not-exist :error)
            (let ((bytes (make-array (file-length stream)
                                     :element-type '(unsigned-byte 8))))
              (read-sequence bytes stream)
              (let ((new-lines (make-array 16 :element-type 'string
                                              :initial-element ""
                                              :adjustable t
                                              :fill-pointer 0))
                    (has-crlf nil)
                    (start 0)
                    (len (length bytes)))
                (loop while (< start len) do
                  (let ((pos start)
                        (line-end len))
                    (loop while (< pos len) do
                      (when (= (aref bytes pos) 10) ; LF
                        (if (and (> pos start) (= (aref bytes (1- pos)) 13))
                            (progn
                              (setf line-end (1- pos))
                              (setf has-crlf t))
                            (setf line-end pos))
                        (return))
                      (incf pos))
                    (let ((str (make-string (- line-end start))))
                      (loop for i from 0 below (- line-end start) do
                        (setf (char str i)
                              (code-char (aref bytes (+ start i)))))
                      (vector-push-extend str new-lines))
                    (setf start (if (< pos len) (1+ pos) len))))
                (when (zerop (length new-lines))
                  (vector-push-extend "" new-lines))
                (setf *lines* new-lines
                      *file-format* (if has-crlf +fmt-cpm+ +fmt-linux+)
                      *current-filename* path
                      *file-modified* 0
                      *cur-row* 0
                      *cur-col* 0
                      *view-top-row* 0
                      *view-left-col* 0
                      *target-vis-col* 0
                      *active-line-row* -1
                      *active-line-dirty* nil
                      *is-loading* 0)
                (unpack-line 0)
                0))))
      (error ()
        (setf *is-loading* 0)
        -1))))

(defun file-save (path format-type)
  (let ((real-path (resolve-cpm-path path)))
    (pack-line *cur-row*)
    (handler-case
        (with-open-file (stream real-path :direction :output
                                          :element-type '(unsigned-byte 8)
                                          :if-exists :supersede
                                          :if-does-not-exist :create)
          (loop for r from 0 below (length *lines*) do
            (let ((line-str (aref *lines* r)))
              (loop for ch across line-str do
                (write-byte (char-code ch) stream))
              (if (= format-type +fmt-cpm+)
                  (progn
                    (write-byte 13 stream)
                    (write-byte 10 stream))
                  (write-byte 10 stream))))
          (setf *current-filename* path
                *file-modified* 0
                *file-format* format-type)
          0)
      (error () -1))))

(defun file-insert (path)
  (let ((real-path (case-insensitive-resolve path)))
    (pack-line *cur-row*)
    (handler-case
        (with-open-file (stream real-path :direction :input
                                          :element-type '(unsigned-byte 8)
                                          :if-does-not-exist :error)
        (let ((bytes (make-array (file-length stream)
                                 :element-type '(unsigned-byte 8))))
          (read-sequence bytes stream)
          (let ((ins-lines (make-array 8 :element-type 'string
                                         :initial-element ""
                                         :adjustable t
                                         :fill-pointer 0))
                (start 0)
                (len (length bytes)))
            (loop while (< start len) do
              (let ((pos start)
                    (line-end len))
                (loop while (< pos len) do
                  (when (= (aref bytes pos) 10)
                    (setf line-end (if (and (> pos start)
                                            (= (aref bytes (1- pos)) 13))
                                       (1- pos)
                                       pos))
                    (return))
                  (incf pos))
                (let ((str (make-string (- line-end start))))
                  (loop for i from 0 below (- line-end start) do
                    (setf (char str i) (code-char (aref bytes (+ start i)))))
                  (vector-push-extend str ins-lines))
                (setf start (if (< pos len) (1+ pos) len))))
            (when (> (length ins-lines) 0)
              (let ((new-vec (make-array (+ (length *lines*)
                                            (length ins-lines))
                                         :element-type 'string
                                         :initial-element ""
                                         :adjustable t
                                         :fill-pointer 0)))
                (loop for r from 0 to *cur-row* do
                  (vector-push-extend (aref *lines* r) new-vec))
                (loop for ins across ins-lines do
                  (vector-push-extend ins new-vec))
                (loop for r from (1+ *cur-row*) below (length *lines*) do
                  (vector-push-extend (aref *lines* r) new-vec))
                (setf *lines* new-vec
                      *file-modified* 1
                      *active-line-row* -1)
                (unpack-line *cur-row*))
              0))))
    (error () -1))))
