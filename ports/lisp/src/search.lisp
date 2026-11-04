;;; search.lisp - Substring search, find next, and search-and-replace
(in-package :se-lisp)

(defparameter *search-query* "")
(defparameter *search-replace* "")
(defparameter *search-case-sensitive* t)
(defparameter *search-had-previous-match* nil)

(defconstant +find-mode-sens+   "Search Pattern: [Case Sensitive  ]")
(defconstant +find-mode-insens+ "Search Pattern: [Case Insensitive]")

(defun find-subslice (haystack needle start-idx case-sens)
  (let ((h-len (length haystack))
        (n-len (length needle)))
    (when (or (zerop n-len) (> (+ start-idx n-len) h-len))
      (return-from find-subslice (values nil nil)))
    (loop for i from start-idx to (- h-len n-len) do
      (let ((match t))
        (loop for j from 0 below n-len do
          (let ((c1 (char haystack (+ i j)))
                (c2 (char needle j)))
            (if case-sens
                (unless (char= c1 c2)
                  (setf match nil)
                  (return))
                (unless (char-equal c1 c2)
                  (setf match nil)
                  (return)))))
        (when match
          (return-from find-subslice (values i t)))))
    (values nil nil)))

(defun find-next-from (start-row start-col query)
  (when (zerop (length query))
    (return-from find-next-from (values nil nil nil)))
  (pack-line *cur-row*)
  (let ((tot (get-total-lines)))
    ;; Search from start-row / start-col to end of document
    (loop for r from start-row below tot do
      (let* ((line (get-line-string r))
             (c-start (if (= r start-row) start-col 0)))
        (multiple-value-bind (col found)
            (find-subslice line query c-start *search-case-sensitive*)
          (when found
            (return-from find-next-from (values r col t))))))
    ;; Wrap around from row 0 to start-row
    (loop for r from 0 to (min start-row (1- tot)) do
      (let* ((line (get-line-string r))
             (limit (if (= r start-row) start-col (length line))))
        (multiple-value-bind (col found)
            (find-subslice line query 0 *search-case-sensitive*)
          (when (and found (< col limit))
            (return-from find-next-from (values r col t))))))
    (values nil nil nil)))

(defun draw-search-input-chars (row col buf cursor-pos flen)
  (let ((init-off (if (>= cursor-pos flen) (1+ (- cursor-pos flen)) 0)))
    (hal-console-locate row col)
    (loop for i from 0 below flen do
      (let ((idx (+ init-off i)))
        (if (< idx (length buf))
            (hal-console-putc (char buf idx))
            (hal-console-putc #\Space))))
    (hal-console-locate row (+ col (- cursor-pos init-off)))
    (hal-console-set-cursor-vis 1)
    (hal-console-flush)))

(defun prompt-search-box (initial is-rep)
  (multiple-value-bind (active-rows active-cols) (get-active-dims)
    (let* ((width +modal-box-width+)
           (height 7)
           (top (if (> active-rows height)
                    (1+ (floor (- active-rows height) 2))
                    1))
           (left (if (> active-cols width)
                     (1+ (floor (- active-cols width) 2))
                     1))
           (flen 24)
           (col (if is-rep (+ left 18) (+ left 14)))
           (title (if is-rep "Replace Text" "Find Text"))
           (desc (if is-rep
                     "Enter replacement text to substitute for match"
                     (if *search-case-sensitive*
                         +find-mode-sens+
                         +find-mode-insens+)))
           (footer (if is-rep
                       "[Enter]=Replace [Tab]=Toggle Case [ESC]=Cancel"
                       "[Enter]=Find  [Tab]=Toggle Case   [ESC]=Cancel")))
      (hal-console-set-cursor-vis 0)
      (modal-draw-frame top left width height title)
      (modal-draw-row-centered (+ top 3) left width desc)
      (let ((field-str (make-string flen :initial-element #\Space)))
        (loop for i from 0 below (min (length initial) flen) do
          (setf (char field-str i) (char initial i)))
        (hal-console-locate (+ top 4) left)
        (if is-rep
            (hal-console-puts
             (format nil "|  Replace with: [~A] |" field-str))
            (hal-console-puts
             (format nil "|      Find: [~A]      |" field-str))))
      (modal-draw-row-centered (+ top 5) left width footer)
      (let ((buf (make-array (length initial) :element-type 'character
                                             :adjustable t
                                             :fill-pointer (length initial))))
        (loop for i from 0 below (length initial) do
          (setf (char buf i) (char initial i)))
        (let ((cursor-pos (length buf)))
          (draw-search-input-chars (+ top 4) col buf cursor-pos flen)
          (loop
            (let ((k (hal-keyboard-wait-key)))
              (cond
                ((= k +key-esc+)
                 (render-all-lines)
                 (return-from prompt-search-box (values "" nil)))
                ((= k +key-enter+)
                 (return-from prompt-search-box (values (copy-seq buf) t)))
                ((= k +key-tab+)
                 (setf *search-case-sensitive* (not *search-case-sensitive*))
                 (unless is-rep
                   (let ((new-desc (if *search-case-sensitive*
                                       +find-mode-sens+
                                       +find-mode-insens+)))
                     (modal-draw-row-centered (+ top 3) left width new-desc)))
                 (draw-search-input-chars (+ top 4) col buf cursor-pos flen))
                ((= k +key-left+)
                 (when (> cursor-pos 0)
                   (decf cursor-pos)
                   (draw-search-input-chars (+ top 4) col buf cursor-pos flen)))
                ((= k +key-right+)
                 (when (< cursor-pos (length buf))
                   (incf cursor-pos)
                   (draw-search-input-chars (+ top 4) col buf cursor-pos flen)))
                ((or (= k +key-home+) (= k +key-ctrl-a+))
                 (setf cursor-pos 0)
                 (draw-search-input-chars (+ top 4) col buf cursor-pos flen))
                ((or (= k +key-end+) (= k +key-ctrl-e+))
                 (setf cursor-pos (length buf))
                 (draw-search-input-chars (+ top 4) col buf cursor-pos flen))
                ((or (= k +key-bs+) (= k 8) (= k 127))
                 (when (> cursor-pos 0)
                   (let ((new-buf
                           (browser-buf-delete-char buf (1- cursor-pos))))
                     (setf buf new-buf)
                     (decf cursor-pos)
                     (draw-search-input-chars (+ top 4) col buf
                                              cursor-pos flen))))
                ((or (= k +key-del+) (= k +key-ctrl-d+))
                 (when (< cursor-pos (length buf))
                   (let ((new-buf (browser-buf-delete-char buf cursor-pos)))
                     (setf buf new-buf)
                     (draw-search-input-chars (+ top 4) col buf
                                              cursor-pos flen))))
                ((and (>= k 32) (<= k 126) (< (length buf) 63))
                 (let ((new-buf (browser-buf-insert-char buf cursor-pos
                                                         (code-char k))))
                   (setf buf new-buf)
                   (incf cursor-pos)
                   (draw-search-input-chars (+ top 4) col buf
                                            cursor-pos flen)))))))))))

(defun do-ctrl-f-find ()
  (multiple-value-bind (query ok) (prompt-search-box *search-query* nil)
    (when (and ok (> (length query) 0))
      (setf *search-query* query)
      (multiple-value-bind (row col found)
          (find-next-from *cur-row* (1+ *cur-col*) query)
        (if found
            (progn
              (pack-line *cur-row*)
              (setf *cur-row* row
                    *cur-col* col)
              (unpack-line *cur-row*)
              (let ((vis (calc-visual-col)))
                (setf *target-vis-col* vis))
              (update-horizontal-pan)
              (setf *search-had-previous-match* t)
              (render-all-lines))
            (progn
              (render-all-lines)
              (modal-alert "Pattern Not Found"
                           "Pattern not found in document" "")))))))

(defun do-ctrl-n-next ()
  (when (zerop (length *search-query*))
    (do-ctrl-f-find)
    (return-from do-ctrl-n-next nil))
  (multiple-value-bind (row col found)
      (find-next-from *cur-row* (1+ *cur-col*) *search-query*)
    (if found
        (progn
          (pack-line *cur-row*)
          (setf *cur-row* row
                *cur-col* col)
          (unpack-line *cur-row*)
          (let ((vis (calc-visual-col)))
            (setf *target-vis-col* vis))
          (update-horizontal-pan)
          (setf *search-had-previous-match* t)
          (render-all-lines))
        (modal-alert "Pattern Not Found"
                     "Pattern not found in document" ""))))

(defun do-ctrl-r-replace ()
  (multiple-value-bind (query ok) (prompt-search-box *search-query* nil)
    (when (and ok (> (length query) 0))
      (setf *search-query* query)
      (multiple-value-bind (rep-str rep-ok)
          (prompt-search-box *search-replace* t)
        (when rep-ok
          (setf *search-replace* rep-str)
          (let ((q-len (length query))
                (rep-len (length rep-str)))
            (multiple-value-bind (row col found)
                (find-next-from *cur-row* *cur-col* query)
              (if found
                  (progn
                    (pack-line *cur-row*)
                    (setf *cur-row* row
                          *cur-col* col)
                    (unpack-line *cur-row*)
                    ;; Replace match in active line
                    (let* ((line (get-line-string row))
                           (before (subseq line 0 col))
                           (after (subseq line
                                          (min (length line) (+ col q-len))))
                           (new-line (concatenate 'string
                                                  before rep-str after)))
                      (setf (aref *lines* row) new-line
                            *cur-col* (+ col rep-len)
                            *file-modified* 1
                            *active-line-row* -1)
                      (unpack-line row)
                      (update-horizontal-pan)
                      (render-all-lines)
                      (modal-notify-status "Replace Complete"
                                           "Text replaced successfully.")))
                  (progn
                    (render-all-lines)
                    (modal-alert "Pattern Not Found"
                                 "Pattern not found in document"
                                 ""))))))))))
