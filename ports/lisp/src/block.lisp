;;; block.lisp - Block selection model and manipulation operations
(in-package :se-lisp)

(defparameter *block-mode* +block-mode-off+)
(defparameter *block-start-row* 0)
(defparameter *block-start-col* 0)
(defparameter *block-end-row* 0)
(defparameter *block-end-col* 0)

(defparameter *norm-start-row* 0)
(defparameter *norm-start-col* 0)
(defparameter *norm-end-row* 0)
(defparameter *norm-end-col* 0)

(defun normalize-block-bounds ()
  (if (= *block-mode* +block-mode-off+)
      (setf *norm-start-row* 0
            *norm-start-col* 0
            *norm-end-row* 0
            *norm-end-col* 0)
      (let ((sr *block-start-row*)
            (sc *block-start-col*)
            (er *block-end-row*)
            (ec *block-end-col*))
        (if (or (< sr er) (and (= sr er) (<= sc ec)))
            (setf *norm-start-row* sr
                  *norm-start-col* sc
                  *norm-end-row* er
                  *norm-end-col* ec)
            (setf *norm-start-row* er
                  *norm-start-col* (1+ ec)
                  *norm-end-row* sr
                  *norm-end-col* (1+ sc))))))

(defun get-norm-bounds ()
  (values *norm-start-row* *norm-start-col*
          *norm-end-row* *norm-end-col*))

(defun set-block-bounds (mode sr sc er ec)
  (setf *block-mode* mode
        *block-start-row* sr
        *block-start-col* sc
        *block-end-row* er
        *block-end-col* ec)
  (normalize-block-bounds))

(defun cancel-block ()
  (setf *block-mode* +block-mode-off+)
  (normalize-block-bounds))

(defun start-new-block-at-cursor ()
  (setf *block-mode* +block-mode-selecting+
        *block-start-row* *cur-row*
        *block-start-col* *cur-col*
        *block-end-row* *cur-row*
        *block-end-col* *cur-col*)
  (normalize-block-bounds))

(defun toggle-block-mode ()
  (if (= *block-mode* +block-mode-off+)
      (start-new-block-at-cursor)
      (cancel-block)))

(defun solidify-block ()
  (when (= *block-mode* +block-mode-selecting+)
    (setf *block-end-row* *cur-row*
          *block-end-col* *cur-col*)
    (normalize-block-bounds)
    (setf *block-start-row* *norm-start-row*
          *block-start-col* *norm-start-col*
          *block-end-row* *norm-end-row*
          *block-end-col* *norm-end-col*
          *block-mode* +block-mode-solidified+)))

(defun get-selected-text ()
  (when (/= *block-mode* +block-mode-off+)
    (when (= *block-mode* +block-mode-selecting+)
      (solidify-block))
    (normalize-block-bounds)
    (multiple-value-bind (sr sc er ec) (get-norm-bounds)
      (when (or (< *cur-row* sr)
                (> *cur-row* er)
                (and (= *cur-row* sr) (< *cur-col* sc))
                (and (= *cur-row* er) (> *cur-col* ec)))
        (cancel-block)
        (return-from get-selected-text nil))
      (when (= sr er)
        (let* ((line (get-line-string sr))
               (len (length line)))
          (when (< sc len)
            (subseq line sc (min ec len))))))))

(defun update-selecting-block-cursor ()
  (when (= *block-mode* +block-mode-selecting+)
    (setf *block-end-row* *cur-row*
          *block-end-col* *cur-col*)
    (normalize-block-bounds)))

(defun is-line-in-block (row)
  (if (= *block-mode* +block-mode-off+)
      nil
      (multiple-value-bind (sr sc er ec) (get-norm-bounds)
        (declare (ignore sc ec))
        (and (>= row sr) (<= row er)))))

(defun is-char-in-block (row col)
  (if (= *block-mode* +block-mode-off+)
      nil
      (multiple-value-bind (sr sc er ec) (get-norm-bounds)
        (cond
          ((and (= row sr) (= row er))
           (and (>= col sc) (< col ec)))
          ((= row sr)
           (>= col sc))
          ((= row er)
           (< col ec))
          ((and (> row sr) (< row er))
           t)
          (t nil)))))

(defun extract-block-lines ()
  (pack-line *cur-row*)
  (multiple-value-bind (sr sc er ec) (get-norm-bounds)
    (let ((result (make-array 4 :element-type 'string
                                :initial-element ""
                                :adjustable t
                                :fill-pointer 0)))
      (cond
        ((= sr er)
         (let* ((line (get-line-string sr))
                (len (length line))
                (start (min sc len))
                (end (min ec len)))
           (if (< start end)
               (vector-push-extend (subseq line start end) result)
               (vector-push-extend "" result))))
        (t
         ;; First line
         (let* ((line (get-line-string sr))
                (len (length line))
                (start (min sc len)))
           (vector-push-extend (subseq line start len) result))
         ;; Middle lines
         (loop for r from (1+ sr) below er do
           (vector-push-extend (get-line-string r) result))
         ;; Last line
         (let* ((line (get-line-string er))
                (len (length line))
                (end (min ec len)))
           (vector-push-extend (subseq line 0 end) result))))
      result)))

(defun do-delete-block ()
  (when (= *block-mode* +block-mode-off+)
    (return-from do-delete-block nil))
  (pack-line *cur-row*)
  (multiple-value-bind (sr sc er ec) (get-norm-bounds)
    (cond
      ((= sr er)
       (let* ((line (get-line-string sr))
              (len (length line))
              (c1 (min sc len))
              (c2 (min ec len)))
         (setf (aref *lines* sr)
               (concatenate 'string (subseq line 0 c1) (subseq line c2 len)))
         (setf *cur-row* sr
               *cur-col* c1)))
      (t
       (let* ((first-line (get-line-string sr))
              (last-line (get-line-string er))
              (c1 (min sc (length first-line)))
              (c2 (min ec (length last-line)))
              (merged (concatenate 'string
                                   (subseq first-line 0 c1)
                                   (subseq last-line c2 (length last-line))))
              (new-vec (make-array (+ 1 sr (- (length *lines*) (1+ er)))
                                   :element-type 'string
                                   :initial-element ""
                                   :adjustable t
                                   :fill-pointer 0)))
         (loop for r from 0 below sr do
           (vector-push-extend (aref *lines* r) new-vec))
         (vector-push-extend merged new-vec)
         (loop for r from (1+ er) below (length *lines*) do
           (vector-push-extend (aref *lines* r) new-vec))
         (setf *lines* new-vec
               *cur-row* sr
               *cur-col* c1))))
    (setf *file-modified* 1
          *active-line-row* -1)
    (unpack-line *cur-row*)
    (cancel-block)))

(defun do-copy-block ()
  (when (= *block-mode* +block-mode-off+)
    (return-from do-copy-block nil))
  (when (= *block-mode* +block-mode-selecting+)
    (solidify-block))
  (normalize-block-bounds)
  (when (is-char-in-block *cur-row* *cur-col*)
    (return-from do-copy-block nil))
  (let ((block-lines (extract-block-lines)))
    (when (zerop (length block-lines))
      (return-from do-copy-block nil))
    (let ((orig-cur-row *cur-row*)
          (orig-cur-col *cur-col*))
      (pack-line *cur-row*)
      (cond
        ((= (length block-lines) 1)
         (let* ((cur (get-line-string *cur-row*))
                (c (min *cur-col* (length cur)))
                (ins (aref block-lines 0))
                (merged (concatenate 'string
                                     (subseq cur 0 c)
                                     ins
                                     (subseq cur c (length cur)))))
           (setf (aref *lines* *cur-row*) merged
                 *cur-col* (+ c (length ins)))))
        (t
         (let* ((cur (get-line-string *cur-row*))
                (c (min *cur-col* (length cur)))
                (prefix (subseq cur 0 c))
                (suffix (subseq cur c (length cur)))
                (first-ins (aref block-lines 0))
                (last-ins (aref block-lines (1- (length block-lines))))
                (new-vec (make-array (+ (length *lines*)
                                        (length block-lines) -1)
                                     :element-type 'string
                                     :initial-element ""
                                     :adjustable t
                                     :fill-pointer 0)))
           (loop for r from 0 below *cur-row* do
             (vector-push-extend (aref *lines* r) new-vec))
           (vector-push-extend (concatenate 'string prefix first-ins) new-vec)
           (loop for i from 1 below (1- (length block-lines)) do
             (vector-push-extend (aref block-lines i) new-vec))
           (vector-push-extend (concatenate 'string last-ins suffix) new-vec)
           (loop for r from (1+ *cur-row*) below (length *lines*) do
             (vector-push-extend (aref *lines* r) new-vec))
           (setf *lines* new-vec
                 *cur-row* (+ *cur-row* (length block-lines) -1)
                 *cur-col* (length last-ins)))))
      (if (> (length block-lines) 1)
          (let ((lines-added (1- (length block-lines))))
            (when (< orig-cur-row *block-start-row*)
              (incf *block-start-row* lines-added)
              (incf *block-end-row* lines-added)
              (normalize-block-bounds)))
          (let ((block-len (length (aref block-lines 0))))
            (when (and (= orig-cur-row *block-start-row*)
                       (<= orig-cur-col *block-start-col*))
              (incf *block-start-col* block-len)
              (incf *block-end-col* block-len)
              (normalize-block-bounds))))
      (setf *file-modified* 1
            *active-line-row* -1)
      (unpack-line *cur-row*))))

(defun do-move-block ()
  (when (/= *block-mode* +block-mode-solidified+)
    (when (= *block-mode* +block-mode-selecting+)
      (solidify-block))
    (when (= *block-mode* +block-mode-off+)
      (return-from do-move-block nil)))
  (normalize-block-bounds)
  (when (is-char-in-block *cur-row* *cur-col*)
    (return-from do-move-block nil))
  (multiple-value-bind (src-start-row src-start-col
                        src-end-row src-end-col)
      (get-norm-bounds)
    (let ((move-dest-row *cur-row*)
          (move-dest-col *cur-col*)
          (dest-is-before nil))
      (when (or (< move-dest-row src-start-row)
                (and (= move-dest-row src-start-row)
                     (< move-dest-col src-start-col)))
        (setf dest-is-before t))
      (do-copy-block)
      (if dest-is-before
          (progn
            (do-delete-block)
            (setf *cur-row* move-dest-row
                  *cur-col* move-dest-col))
          (progn
            (setf *block-start-row* src-start-row
                  *block-start-col* src-start-col
                  *block-end-row* src-end-row
                  *block-end-col* src-end-col
                  *block-mode* +block-mode-solidified+)
            (normalize-block-bounds)
            (do-delete-block)
            (if (= src-start-row src-end-row)
                (if (= move-dest-row src-start-row)
                    (let ((blk-len (- src-end-col src-start-col)))
                      (setf *cur-row* move-dest-row
                            *cur-col* (if (>= move-dest-col blk-len)
                                          (- move-dest-col blk-len)
                                          0)))
                    (setf *cur-row* move-dest-row
                          *cur-col* move-dest-col))
                (let ((k (- src-end-row src-start-row)))
                  (setf *cur-row* (if (>= move-dest-row k)
                                      (- move-dest-row k)
                                      0)
                        *cur-col* move-dest-col)))))
      (setf *block-mode* +block-mode-solidified+
            *block-start-row* *cur-row*
            *block-start-col* *cur-col*)
      (if (= src-start-row src-end-row)
          (setf *block-end-row* *cur-row*
                *block-end-col* (+ *cur-col* (- src-end-col src-start-col)))
          (let ((k (- src-end-row src-start-row)))
            (setf *block-end-row* (+ *cur-row* k)
                  *block-end-col* src-end-col)))
      (normalize-block-bounds)
      (setf *target-vis-col* (calc-visual-col)
            *file-modified* 1
            *active-line-row* -1)
      (unpack-line *cur-row*))))

(defun block-save-to-file (path)
  (let ((real-path (resolve-cpm-path path)))
    (pack-line *cur-row*)
    (multiple-value-bind (sr sc er ec) (get-norm-bounds)
      (declare (ignore sc ec))
      (handler-case
          (with-open-file (stream real-path :direction :output
                                            :element-type '(unsigned-byte 8)
                                            :if-exists :supersede
                                            :if-does-not-exist :create)
          (loop for r from sr to (min er (1- (get-total-lines))) do
            (let ((line-str (get-line-string r)))
              (loop for ch across line-str do
                (write-byte (char-code ch) stream))
              (if (= *file-format* +fmt-cpm+)
                  (progn
                    (write-byte 13 stream)
                    (write-byte 10 stream))
                  (write-byte 10 stream))))
          0)
      (error () -1)))))
