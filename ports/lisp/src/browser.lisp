;;; browser.lisp - Tier 1 Full-Screen File Open, Save, Insert Browser
(in-package :se-lisp)

(defparameter *browser-target-line* 0)

(defun get-browser-target-line ()
  *browser-target-line*)

(defun set-browser-target-line (line)
  (setf *browser-target-line* line))

(defun split-filename-and-line (input)
  (let ((colon (position #\: input :from-end t)))
    (if (and colon (< colon (1- (length input))))
        (let* ((suffix (subseq input (1+ colon)))
               (n (parse-integer suffix :junk-allowed t)))
          (if (and n (> n 0))
              (values (subseq input 0 colon) n)
              (values input 0)))
        (values input 0))))

(defun match-wildcard (pat-str text-str)
  (let ((pat-i 0)
        (txt-i 0)
        (star-p -1)
        (star-t 0)
        (p-len (length pat-str))
        (t-len (length text-str)))
    (loop while (< txt-i t-len) do
      (cond
        ((and (< pat-i p-len)
              (or (char= (char pat-str pat-i) #\?)
                  (char-equal (char pat-str pat-i) (char text-str txt-i))))
         (incf pat-i)
         (incf txt-i))
        ((and (< pat-i p-len) (char= (char pat-str pat-i) #\*))
         (setf star-p pat-i
               pat-i (1+ pat-i)
               star-t txt-i))
        ((/= star-p -1)
         (setf pat-i (1+ star-p)
               star-t (1+ star-t)
               txt-i star-t))
        (t
         (return-from match-wildcard nil))))
    (loop while (and (< pat-i p-len) (char= (char pat-str pat-i) #\*)) do
      (incf pat-i))
    (= pat-i p-len)))

(defun is-filter-spec (input)
  (or (find #\* input)
      (find #\? input)))

(defun string-has-suffix-p (str suffix)
  (let ((slen (length str))
        (xlen (length suffix)))
    (and (>= slen xlen)
         (string= (subseq str (- slen xlen)) suffix))))

(defun directory-exists-p (path)
  (let ((st (ignore-errors (sb-posix:stat path))))
    (and st (sb-posix:s-isdir (sb-posix:stat-mode st)))))

(defun scan-filtered-files (dir-path filter-spec)
  (let ((dir (if (or (null dir-path) (zerop (length dir-path))) "." dir-path))
        (dirs nil)
        (files nil)
        (entries (make-array 16 :element-type 'string
                                :initial-element ""
                                :adjustable t
                                :fill-pointer 0)))
    (handler-case
        (let ((d (sb-posix:opendir dir)))
          (unwind-protect
               (loop for entry = (sb-posix:readdir d)
                     while (and entry (not (sb-alien:null-alien entry))) do
                       (let ((name (sb-posix:dirent-name entry)))
                         (unless (and (> (length name) 0)
                                      (char= (char name 0) #\.))
                           (let* ((full (if (or (string= dir "/")
                                                (string= dir "."))
                                            name
                                            (format nil "~A/~A" dir name)))
                                  (st (ignore-errors (sb-posix:stat full)))
                                  (is-dir (and st (sb-posix:s-isdir
                                                   (sb-posix:stat-mode st)))))
                             (if is-dir
                                 (push (format nil "~A/" name) dirs)
                                 (push name files))))))
            (sb-posix:closedir d)))
      (error ()))
    ;; Check if root
    (let* ((tn (ignore-errors (truename dir)))
           (is-root (and tn (string= (namestring tn) "/"))))
      (unless is-root
        (vector-push-extend "../" entries)))
    ;; Sort dirs
    (setf dirs (sort dirs (lambda (a b) (string-lessp a b))))
    (loop for d in dirs do
      (when (< (length entries) +max-browser-files+)
        (vector-push-extend d entries)))
    ;; Filter and sort files
    (let ((matched-files nil))
      (loop for f in files do
        (when (match-wildcard filter-spec f)
          (push f matched-files)))
      (setf matched-files (sort matched-files (lambda (a b)
                                                (string-lessp a b))))
      (loop for f in matched-files do
        (when (< (length entries) +max-browser-files+)
          (vector-push-extend f entries))))
    entries))

(defun render-browser-grid-row (row left-pad page-start page-count grid-r
                                num-cols col-width files focus-grid grid-sel)
  (hal-console-locate row 1)
  (hal-console-putc #\~)
  (loop for i from 0 below left-pad do
    (hal-console-putc #\Space))
  (loop for c from 0 below num-cols do
    (let ((idx (+ page-start (* grid-r num-cols) c)))
      (if (and (< idx (+ page-start page-count)) (< idx (length files)))
          (let* ((name (aref files idx))
                 (max-text (max 1 (- col-width 2)))
                 (trunc (if (> (length name) max-text)
                            (if (and (string/= name "")
                                     (char= (char name (1- (length name)))
                                            #\/)
                                     (> max-text 1))
                                (concatenate 'string
                                             (subseq name 0 (1- max-text))
                                             "/")
                                (subseq name 0 max-text))
                            name))
                 (is-sel (and focus-grid (= idx grid-sel)))
                 (inter-pad (max 2 (- col-width max-text))))
            (when is-sel
              (hal-console-set-attr +attr-inverse+))
            (hal-console-puts trunc)
            (when (< (length trunc) max-text)
              (loop for p from 0 below (- max-text (length trunc)) do
                (hal-console-putc #\Space)))
            (when is-sel
              (hal-console-set-attr +attr-normal+))
            (loop for p from 0 below inter-pad do
              (hal-console-putc #\Space)))
          (loop for p from 0 below col-width do
            (hal-console-putc #\Space)))))
  (hal-console-clear-eol))

(defun render-browser-prompt (prompt-row left-pad box-width mode
                              input-buf input-pos focus-grid)
  (let ((prompt-txt (case mode
                      (4 "Load Plugin (.so):")
                      ((1 3) "Enter filename to save:")
                      (2 "Enter filename to insert:")
                      (otherwise "Enter filename to open:")))
        (scroll-off (if (>= input-pos box-width)
                        (1+ (- input-pos box-width))
                        0)))
    (let ((box-str (make-string box-width :initial-element #\Space)))
      (loop for i from 0 below box-width do
        (let ((idx (+ scroll-off i)))
          (when (< idx (length input-buf))
            (setf (char box-str i) (char input-buf idx)))))
      (let ((mode-hint (if focus-grid
                           "]  [TAB]=Edit Name  [Enter]=OK"
                           "]  [TAB]=Select File          ")))
        (hal-console-locate prompt-row 1)
        (hal-console-putc #\~)
        (loop for i from 0 below left-pad do
          (hal-console-putc #\Space))
        (hal-console-set-attr +attr-inverse+)
        (hal-console-puts prompt-txt)
        (hal-console-set-attr +attr-normal+)
        (hal-console-puts " [")
        (hal-console-puts box-str)
        (hal-console-puts mode-hint)
        (hal-console-clear-eol)
        (if focus-grid
            (hal-console-set-cursor-vis 0)
            (let ((prompt-col (+ left-pad (length prompt-txt) 4
                                 (- input-pos scroll-off))))
              (hal-console-locate prompt-row prompt-col)
              (hal-console-set-cursor-vis 1)))))))

(defun browser-buf-insert-char (buf pos ch)
  (let* ((len (length buf))
         (new-buf (make-array (1+ len) :element-type 'character
                                       :adjustable t
                                       :fill-pointer (1+ len))))
    (loop for i from 0 below pos do
      (setf (char new-buf i) (char buf i)))
    (setf (char new-buf pos) ch)
    (loop for i from pos below len do
      (setf (char new-buf (1+ i)) (char buf i)))
    new-buf))

(defun browser-buf-delete-char (buf pos)
  (let* ((len (length buf))
         (new-buf (make-array (1- len) :element-type 'character
                                       :adjustable t
                                       :fill-pointer (1- len))))
    (loop for i from 0 below pos do
      (setf (char new-buf i) (char buf i)))
    (loop for i from (1+ pos) below len do
      (setf (char new-buf (1- i)) (char buf i)))
    new-buf))

(defun browser-do-chdir (target)
  (handler-case
      (progn
        (sb-posix:chdir target)
        (let ((cwd (sb-posix:getcwd)))
          (setf *default-pathname-defaults*
                (pathname (format nil "~A/" cwd)))
          cwd))
    (error () nil)))

(defun reposition-hl-on (target-name files-vec page-items)
  (let ((found -1)
        (n (length files-vec)))
    (if (and target-name (> (length target-name) 0))
        (loop for i from 0 below n do
          (when (string= (aref files-vec i) target-name)
            (setf found i)
            (return)))
        nil)
    (let* ((new-sel (cond
                      ((>= found 0) found)
                      ((>= n 1) (min (max 0 (length files-vec)) (1- n)))
                      (t 0)))
           (new-page (if (> page-items 0)
                         (floor new-sel page-items)
                         0)))
      (values new-sel new-page))))

(defun browser-linux-delete (current-dir filter-spec files-vec grid-sel
                             cur-page page-items)
  (if (>= grid-sel (length files-vec))
      (values files-vec grid-sel cur-page)
      (let ((entry-name (aref files-vec grid-sel)))
        (if (string= entry-name "../")
            (values files-vec grid-sel cur-page)
            (progn
              (if (string-has-suffix-p entry-name "/")
                  (let ((msg1 (format nil " Delete directory: ~A?" entry-name)))
                    (if (/= (modal-confirm-50x7
                             "Delete Directory"
                             msg1
                             "Directory must be empty. Cannot be undone.")
                            +modal-res-yes+)
                        (return-from browser-linux-delete
                          (values files-vec grid-sel cur-page))
                        (let* ((clean-name (subseq entry-name 0
                                                   (1- (length entry-name))))
                               (full-path (format nil "~A/~A" current-dir
                                                  clean-name)))
                          (unless (hal-fs-delete-directory full-path)
                            (modal-alert
                             "Directory Deletion Failed"
                             "Directory is not empty or access denied."
                             "")
                            (return-from browser-linux-delete
                              (values files-vec grid-sel cur-page))))))
                  (let ((msg1 (format nil " Delete file: ~A?" entry-name)))
                    (if (/= (modal-confirm-50x7
                             "Delete File"
                             msg1
                             "This action is permanent and cannot be undone.")
                            +modal-res-yes+)
                        (return-from browser-linux-delete
                          (values files-vec grid-sel cur-page))
                        (let ((full-path (format nil "~A/~A" current-dir
                                                 entry-name)))
                          (unless (hal-fs-delete-file full-path)
                            (modal-alert
                             "File Deletion Failed"
                             "File is read-only or access denied."
                             "")
                            (return-from browser-linux-delete
                              (values files-vec grid-sel cur-page)))))))
              (let ((new-files (scan-filtered-files current-dir filter-spec)))
                (multiple-value-bind (ns np)
                    (reposition-hl-on "" new-files page-items)
                  (values new-files ns np))))))))

(defun browser-linux-rename (current-dir filter-spec files-vec grid-sel
                             cur-page page-items)
  (if (>= grid-sel (length files-vec))
      (values files-vec grid-sel cur-page)
      (let ((entry-name (aref files-vec grid-sel)))
        (if (string= entry-name "../")
            (values files-vec grid-sel cur-page)
            (if (string-has-suffix-p entry-name "/")
                (let* ((orig-name
                        (subseq entry-name 0 (1- (length entry-name))))
                       (desc (format nil " Enter new name for directory '~A'"
                                     orig-name)))
                  (multiple-value-bind (res new-name)
                      (modal-prompt-input-50x7
                       "Rename Directory"
                       desc
                       "| New name: ["
                       "| [Enter]=Rename                [ESC]=Cancel     |"
                       orig-name
                       256)
                    (if (or (/= res +modal-res-yes+)
                            (zerop (length new-name))
                            (string= new-name orig-name))
                        (values files-vec grid-sel cur-page)
                        (let ((old-path (format nil "~A/~A" current-dir
                                                orig-name))
                              (new-path (format nil "~A/~A" current-dir
                                                new-name)))
                          (when (probe-file new-path)
                            (when (/= (modal-confirm-50x7
                                       "Overwrite Directory"
                                       " Directory already exists. Overwrite?"
                                       "Existing contents will be replaced.")
                                      +modal-res-yes+)
                              (return-from browser-linux-rename
                                (values files-vec grid-sel cur-page))))
                          (unless (hal-fs-rename old-path new-path)
                            (modal-alert
                             "Directory Rename Failed"
                             "Target exists, read-only, or access denied."
                             "")
                            (return-from browser-linux-rename
                              (values files-vec grid-sel cur-page)))
                          (let* ((final-entry (format nil "~A/" new-name))
                                 (new-files (scan-filtered-files current-dir
                                                                filter-spec)))
                            (multiple-value-bind (ns np)
                                (reposition-hl-on final-entry new-files
                                                  page-items)
                              (values new-files ns np)))))))
                (let* ((desc (format nil " Enter new filename for '~A'"
                                     entry-name)))
                  (multiple-value-bind (res new-name)
                      (modal-prompt-input-50x7
                       "Rename File"
                       desc
                       "| New name: ["
                       "| [Enter]=Rename                [ESC]=Cancel     |"
                       entry-name
                       256)
                    (if (or (/= res +modal-res-yes+)
                            (zerop (length new-name))
                            (string= new-name entry-name))
                        (values files-vec grid-sel cur-page)
                        (let ((old-path (format nil "~A/~A" current-dir
                                                entry-name))
                              (new-path (format nil "~A/~A" current-dir
                                                new-name)))
                          (when (probe-file new-path)
                            (when (/= (modal-confirm-50x7
                                       "Overwrite File"
                                       " File already exists. Overwrite?"
                                       "Existing contents will be replaced.")
                                      +modal-res-yes+)
                              (return-from browser-linux-rename
                                (values files-vec grid-sel cur-page))))
                          (unless (hal-fs-rename old-path new-path)
                            (modal-alert
                             "File Rename Failed"
                             "Target exists, read-only, or access denied."
                             "")
                            (return-from browser-linux-rename
                              (values files-vec grid-sel cur-page)))
                          (let ((new-files (scan-filtered-files current-dir
                                                               filter-spec)))
                            (multiple-value-bind (ns np)
                                (reposition-hl-on new-name new-files page-items)
                              (values new-files ns np))))))))))))

(defun browser-linux-copy (current-dir filter-spec files-vec grid-sel
                           cur-page page-items)
  (if (>= grid-sel (length files-vec))
      (values files-vec grid-sel cur-page)
      (let ((entry-name (aref files-vec grid-sel)))
        (if (or (string= entry-name "../")
                (string-has-suffix-p entry-name "/"))
            (values files-vec grid-sel cur-page)
            (let* ((dot (position #\. entry-name :from-end t))
                   (default-dest (if (and dot (> dot 0))
                                     (format nil "~A.BAK"
                                             (subseq entry-name 0 dot))
                                     (format nil "~A.BAK" entry-name))))
              (multiple-value-bind (res new-dest)
                  (modal-prompt-input-50x7
                   "Copy File"
                   " Enter destination copy filename"
                   "| Copy to:  ["
                   "| [Enter]=Copy                  [ESC]=Cancel     |"
                   default-dest
                   256)
                (if (or (/= res +modal-res-yes+)
                        (zerop (length new-dest)))
                    (values files-vec grid-sel cur-page)
                    (let ((src-path (format nil "~A/~A" current-dir entry-name))
                          (dst-path (format nil "~A/~A" current-dir new-dest)))
                      (if (string= src-path dst-path)
                          (values files-vec grid-sel cur-page)
                          (progn
                            (when (probe-file dst-path)
                              (when (/= (modal-confirm-50x7
                                         "Overwrite File"
                                         " File already exists. Overwrite?"
                                         "Existing contents will be replaced.")
                                        +modal-res-yes+)
                                (return-from browser-linux-copy
                                  (values files-vec grid-sel cur-page))))
                            (unless (hal-fs-copy-file src-path dst-path)
                              (modal-alert
                               "File Copy Failed"
                               "Disk full, read-only, or access denied."
                               "")
                              (return-from browser-linux-copy
                                (values files-vec grid-sel cur-page)))
                            (let ((new-files (scan-filtered-files current-dir
                                                                 filter-spec)))
                              (multiple-value-bind (ns np)
                                  (reposition-hl-on new-dest new-files
                                                    page-items)
                                (values new-files ns np)))))))))))))

(defun browser-linux-newdir (current-dir filter-spec files-vec grid-sel
                            cur-page page-items)
  (multiple-value-bind (res dir-name)
      (modal-prompt-input-50x7
       "Create Directory"
       " Enter new directory name to create"
       "| Directory: ["
       "| [Enter]=Create                [ESC]=Cancel     |"
       ""
       256)
    (if (or (/= res +modal-res-yes+)
            (zerop (length dir-name)))
        (values files-vec grid-sel cur-page)
        (let ((full-path (format nil "~A/~A" current-dir dir-name)))
          (unless (hal-fs-create-directory full-path)
            (modal-alert
             "Create Directory Failed"
             "Directory exists, invalid name, or access denied."
             "")
            (return-from browser-linux-newdir
              (values files-vec grid-sel cur-page)))
          (let* ((final-entry (format nil "~A/" dir-name))
                 (new-files (scan-filtered-files current-dir filter-spec)))
            (multiple-value-bind (ns np)
                (reposition-hl-on final-entry new-files page-items)
              (values new-files ns np)))))))


(defun run-browser-dialog (mode default-name)
  (let ((prev-splash *is-splash-screen*)
        (current-dir (sb-posix:getcwd))
        (filter-spec (if (= mode 4) "*.so" "*.*")))
    (setf *is-splash-screen* 1)
    (set-browser-target-line 0)
    (let* ((files (scan-filtered-files current-dir filter-spec))
           (input-buf (make-array 0 :element-type 'character
                                    :adjustable t
                                    :fill-pointer 0))
           (input-pos 0)
           (cur-page 0)
           (grid-sel 0)
           (focus-grid nil)
           (need-full-render t)
           (saved-prompt-row 20)
           (saved-left-pad 2)
           (saved-box-width 20)
           (title-prefix (case mode
                           (4 "LOAD PLUGIN")
                           (1 "SAVE FILE")
                           (3 "SAVE BLOCK")
                           (2 "INSERT FILE")
                           (otherwise "OPEN FILE"))))
      (when (and (= mode 1) default-name (> (length default-name) 0))
        (loop for ch across default-name do
          (vector-push-extend ch input-buf))
        (setf input-pos (length input-buf)))
      (loop
        (multiple-value-bind (active-rows active-cols) (get-active-dims)
          (let* ((rule-width (max 78 (- active-cols 2)))
                 (num-cols 5)
                 (col-width 15))
            (cond
              ((>= active-cols 160)
               (setf num-cols (min 10 (max 5 (floor (- rule-width 2) 20)))
                     col-width (floor (- rule-width 2) num-cols)))
              ((>= active-cols 120)
               (setf num-cols 7
                     col-width (max 16 (floor (- rule-width 2) 7))))
              ((>= active-cols 100)
               (setf num-cols 5
                     col-width (floor (- rule-width 2) 5))))
            (let* ((grid-w (* num-cols col-width))
                   (left-pad (max 2 (if (> rule-width grid-w)
                                        (floor (- rule-width grid-w) 2)
                                        2)))
                   (max-rows (if (> active-rows 26) (- active-rows 12) 12))
                   (grid-rows (if (and (>= active-rows 40) (< max-rows 28))
                                  28
                                  max-rows))
                   (page-items (* num-cols grid-rows))
                   (total-pages (max 1 (ceiling (length files) page-items))))
              (when (>= cur-page total-pages)
                (setf cur-page (1- total-pages)))
              (let* ((prompt-txt (case mode
                                   (4 "Load Plugin (.so):")
                                   ((1 3) "Enter filename to save:")
                                   (2 "Enter filename to insert:")
                                   (otherwise "Enter filename to open:")))
                     (box-col (+ left-pad (length prompt-txt) 4))
                     (avail-box (- active-cols (+ box-col 32)))
                     (box-width (max 20 (min 45 avail-box)))
                     (double-rule (make-string rule-width
                                               :initial-element #\=))
                     (single-rule (make-string rule-width
                                               :initial-element #\-)))
                (when need-full-render
                  (loop for r from 1 below active-rows do
                    (hal-console-locate r 1)
                    (hal-console-putc #\~)
                    (hal-console-clear-eol))
                  (let* ((page-start (* cur-page page-items))
                         (page-count (min page-items
                                          (max 0 (- (length files)
                                                    page-start))))
                         (actual-grid-rows (if (> page-count 0)
                                               (ceiling page-count num-cols)
                                               0))
                         (file-area-rows (if (> page-count 0)
                                             (1+ actual-grid-rows)
                                             2))
                         (is-save (or (= mode 1) (= mode 3)))
                         (prompt-rows (+ 3
                                         (if (>= total-pages 2) 1 0)
                                         (if is-save 1 0)))
                         (body-rows (+ file-area-rows prompt-rows))
                         (avail-r (max 0 (- active-rows (+ 4 body-rows))))
                         (top-pad (floor avail-r 2)))
                    (loop for r from 1 to top-pad do
                      (hal-console-locate r 1)
                      (hal-console-putc #\~)
                      (hal-console-clear-eol))
                    (let ((cur-r (1+ top-pad)))
                      (hal-console-locate cur-r 1)
                      (hal-console-putc #\~)
                      (hal-console-puts double-rule)
                      (hal-console-clear-eol)
                      (incf cur-r)
                      ;; Title
                      (let* ((title-full (format nil "~A (DIRECTORY - ~A)"
                                                 title-prefix current-dir))
                             (title (if (> (length title-full) (- rule-width 4))
                                        (concatenate 'string
                                                     (subseq title-full 0
                                                             (- rule-width 8))
                                                     "...)")
                                        title-full))
                             (title-sp (max 1 (floor (- active-cols
                                                        (length title)) 2))))
                        (hal-console-locate cur-r 1)
                        (hal-console-putc #\~)
                        (loop for i from 1 below title-sp do
                          (hal-console-putc #\Space))
                        (hal-console-puts title)
                        (hal-console-clear-eol)
                        (incf cur-r))
                      (hal-console-locate cur-r 1)
                      (hal-console-putc #\~)
                      (hal-console-puts double-rule)
                      (hal-console-clear-eol)
                      (incf cur-r)
                      ;; Grid or No files
                      (if (zerop page-count)
                          (progn
                            (hal-console-locate cur-r 1)
                            (hal-console-putc #\~)
                            (loop for i from 0 below left-pad do
                              (hal-console-putc #\Space))
                            (hal-console-puts "[No files found in directory]")
                            (hal-console-clear-eol)
                            (incf cur-r))
                          (loop for gr from 0 below actual-grid-rows do
                            (render-browser-grid-row cur-r left-pad page-start
                                                    page-count gr num-cols
                                                    col-width files focus-grid
                                                    grid-sel)
                            (incf cur-r)))
                      (hal-console-locate cur-r 1)
                      (hal-console-putc #\~)
                      (hal-console-clear-eol)
                      (incf cur-r)
                      (hal-console-locate cur-r 1)
                      (hal-console-putc #\~)
                      (hal-console-puts single-rule)
                      (hal-console-clear-eol)
                      (incf cur-r)
                      (when (>= total-pages 2)
                        (hal-console-locate cur-r 1)
                        (hal-console-putc #\~)
                        (loop for i from 0 below left-pad do
                          (hal-console-putc #\Space))
                        (hal-console-puts
                         (format nil "[Page ~D/~D]  <PgUp>/<PgDn>=Page"
                                 (1+ cur-page) total-pages))
                        (hal-console-clear-eol)
                        (incf cur-r))
                      (when is-save
                        (hal-console-locate cur-r 1)
                        (hal-console-putc #\~)
                        (loop for i from 0 below left-pad do
                          (hal-console-putc #\Space))
                        (hal-console-puts
                         (format nil "Format: [~A]   [^F]=Toggle Format"
                                 (if (= *file-format* +fmt-cpm+)
                                     "CP/M" "Linux")))
                        (hal-console-clear-eol)
                        (incf cur-r))
                      (hal-console-locate cur-r 1)
                      (hal-console-putc #\~)
                      (loop for i from 0 below left-pad do
                        (hal-console-putc #\Space))
                      (if focus-grid
                          (progn
                            (hal-console-puts
                             (concatenate 'string
                              "[ESC]=Cancel [D]=Del [R]=Ren "
                              "[C]=Copy [N]=NewDir "))
                            (if (>= total-pages 2)
                                (hal-console-puts "<PgUp>/<PgDn>")
                                (hal-console-puts "Enter [path/]")))
                          (hal-console-puts
                           (concatenate 'string
                                        "[ESC]=Cancel  "
                                        "Enter [path/][pattern] to list "
                                        "(e.g. src/, *.c, *.txt)")))
                      (hal-console-clear-eol)
                      (incf cur-r)
                      (setf saved-prompt-row cur-r
                            saved-left-pad left-pad
                            saved-box-width box-width)
                      (render-browser-prompt saved-prompt-row saved-left-pad
                                             saved-box-width mode input-buf
                                             input-pos focus-grid)
                      (loop for r from (1+ saved-prompt-row)
                            below active-rows do
                        (hal-console-locate r 1)
                        (hal-console-putc #\~)
                        (hal-console-clear-eol))
                      (render-status-bar)
                      (setf need-full-render nil))))
                (let ((k (hal-keyboard-wait-key)))
                  (when (> k 0)
                    (cond
                      ((= k +key-esc+)
                       (hal-console-set-cursor-vis 1)
                       (setf *is-splash-screen* prev-splash)
                       (return-from run-browser-dialog ""))
                      ((and (or (= mode 1) (= mode 3)) (= k +key-ctrl-f+))
                       (setf *file-format* (if (= *file-format* +fmt-cpm+)
                                               +fmt-linux+
                                               +fmt-cpm+)
                             need-full-render t))
                      ((or (= k +key-pgup+) (= k +key-ctrl-u+))
                       (when (> cur-page 0)
                         (decf cur-page)
                         (setf grid-sel (* cur-page page-items)
                               need-full-render t)))
                      ((or (= k +key-pgdn+) (= k +key-ctrl-v+))
                       (when (< (1+ cur-page) total-pages)
                         (incf cur-page)
                         (setf grid-sel (* cur-page page-items)
                               need-full-render t)))
                      ((= k +key-tab+)
                       (when (> (length files) 0)
                         (setf focus-grid (not focus-grid))
                         (when focus-grid
                           (let ((page-start (* cur-page page-items)))
                             (when (or (< grid-sel page-start)
                                       (>= grid-sel (+ page-start page-items))
                                       (>= grid-sel (length files)))
                               (setf grid-sel page-start)))
                           (setf (fill-pointer input-buf) 0)
                           (loop for ch across (aref files grid-sel) do
                             (vector-push-extend ch input-buf))
                           (setf input-pos (length input-buf)))
                         (setf need-full-render t)))
                      (focus-grid
                       (cond
                         ((or (= k (char-code #\d))
                              (= k (char-code #\D))
                              (= k +key-del+))
                          (multiple-value-bind (nf ng np)
                              (browser-linux-delete current-dir filter-spec
                                                    files grid-sel cur-page
                                                    page-items)
                            (setf files nf
                                  grid-sel ng
                                  cur-page np
                                  focus-grid (> (length files) 0)
                                  need-full-render t)
                            (setf (fill-pointer input-buf) 0)
                            (when (> (length files) 0)
                              (loop for ch across (aref files grid-sel) do
                                (vector-push-extend ch input-buf)))
                            (setf input-pos (length input-buf))))
                         ((or (= k (char-code #\r))
                              (= k (char-code #\R)))
                          (multiple-value-bind (nf ng np)
                              (browser-linux-rename current-dir filter-spec
                                                    files grid-sel cur-page
                                                    page-items)
                            (setf files nf
                                  grid-sel ng
                                  cur-page np
                                  focus-grid (> (length files) 0)
                                  need-full-render t)
                            (setf (fill-pointer input-buf) 0)
                            (when (> (length files) 0)
                              (loop for ch across (aref files grid-sel) do
                                (vector-push-extend ch input-buf)))
                            (setf input-pos (length input-buf))))
                         ((or (= k (char-code #\c))
                              (= k (char-code #\C)))
                          (multiple-value-bind (nf ng np)
                              (browser-linux-copy current-dir filter-spec
                                                  files grid-sel cur-page
                                                  page-items)
                            (setf files nf
                                  grid-sel ng
                                  cur-page np
                                  focus-grid (> (length files) 0)
                                  need-full-render t)
                            (setf (fill-pointer input-buf) 0)
                            (when (> (length files) 0)
                              (loop for ch across (aref files grid-sel) do
                                (vector-push-extend ch input-buf)))
                            (setf input-pos (length input-buf))))
                         ((or (= k (char-code #\n))
                              (= k (char-code #\N)))
                          (multiple-value-bind (nf ng np)
                              (browser-linux-newdir current-dir filter-spec
                                                    files grid-sel cur-page
                                                    page-items)
                            (setf files nf
                                  grid-sel ng
                                  cur-page np
                                  focus-grid (> (length files) 0)
                                  need-full-render t)
                            (setf (fill-pointer input-buf) 0)
                            (when (> (length files) 0)
                              (loop for ch across (aref files grid-sel) do
                                (vector-push-extend ch input-buf)))
                            (setf input-pos (length input-buf))))
                         (t
                          (let ((prev-sel grid-sel))
                            (cond
                              ((= k +key-left+)
                               (when (> grid-sel 0) (decf grid-sel))
                               (setf cur-page (floor grid-sel page-items)
                                     need-full-render t))
                              ((= k +key-right+)
                               (when (< (1+ grid-sel) (length files))
                                 (incf grid-sel))
                               (setf cur-page (floor grid-sel page-items)
                                     need-full-render t))
                              ((= k +key-up+)
                               (when (>= grid-sel num-cols)
                                 (decf grid-sel num-cols))
                               (setf cur-page (floor grid-sel page-items)
                                     need-full-render t))
                              ((= k +key-down+)
                               (when (< (+ grid-sel num-cols) (length files))
                                 (incf grid-sel num-cols))
                               (setf cur-page (floor grid-sel page-items)
                                     need-full-render t))
                              ((= k +key-enter+)
                               (let ((selected (aref files grid-sel)))
                                 (if (string-has-suffix-p selected "/")
                                     (let* ((raw (if (string= selected "../")
                                                     ".."
                                                     (subseq selected 0
                                                             (1- (length
                                                                  selected)))))
                                            (nd (browser-do-chdir raw)))
                                       (when nd
                                         (setf current-dir nd
                                               files (scan-filtered-files
                                                      current-dir filter-spec)
                                               cur-page 0
                                               grid-sel 0
                                               (fill-pointer input-buf) 0)
                                         (when (> (length files) 0)
                                           (loop for ch across (aref files 0) do
                                             (vector-push-extend ch input-buf)))
                                         (setf input-pos (length input-buf)
                                               need-full-render t)))
                                     (cond
                                       ((and (or (= mode 1) (= mode 3))
                                             (probe-file selected)
                                             (/= (modal-confirm-overwrite
                                                  selected)
                                                 +modal-res-yes+))
                                        (setf need-full-render t))
                                       (t
                                        (hal-console-set-cursor-vis 1)
                                        (setf *is-splash-screen* prev-splash)
                                        (return-from run-browser-dialog
                                          selected)))))))
                            (when (and (/= grid-sel prev-sel)
                                       (< grid-sel (length files)))
                              (setf (fill-pointer input-buf) 0)
                              (loop for ch across (aref files grid-sel) do
                                (vector-push-extend ch input-buf))
                              (setf input-pos (length input-buf)
                                    need-full-render t))))))
                      (t
                       (cond
                         ((= k +key-enter+)
                          (when (> (length input-buf) 0)
                            (let ((entered (copy-seq input-buf)))
                              (if (is-filter-spec entered)
                                  (progn
                                    (setf filter-spec entered
                                          files (scan-filtered-files
                                                 current-dir filter-spec)
                                          cur-page 0
                                          grid-sel 0
                                          (fill-pointer input-buf) 0
                                          input-pos 0
                                          need-full-render t))
                                  (let ((is-dir (or (string-has-suffix-p
                                                     entered "/")
                                                    (string= entered "..")
                                                    (directory-exists-p
                                                     entered))))
                                    (if is-dir
                                        (let* ((raw
                                                 (cond
                                                   ((or (string= entered "../")
                                                        (string= entered ".."))
                                                    "..")
                                                   ((string-has-suffix-p
                                                     entered "/")
                                                    (subseq entered 0
                                                            (1- (length
                                                                 entered))))
                                                   (t entered)))
                                               (nd (browser-do-chdir raw)))
                                          (when nd
                                            (setf current-dir nd
                                                  files (scan-filtered-files
                                                         current-dir
                                                         filter-spec)
                                                  cur-page 0
                                                  grid-sel 0
                                                  (fill-pointer input-buf) 0
                                                  input-pos 0
                                                  need-full-render t)))
                                        (multiple-value-bind (file-part
                                                              target-line)
                                            (split-filename-and-line entered)
                                          (let ((real-file
                                                  (case-insensitive-resolve
                                                   file-part)))
                                            (cond
                                              ((and (or (= mode 0) (= mode 2)
                                                        (= mode 4))
                                                    (not (probe-file
                                                          real-file)))
                                               (modal-file-not-found file-part)
                                               (setf need-full-render t))
                                              ((and (or (= mode 1) (= mode 3))
                                                    (probe-file real-file)
                                                    (/= (modal-confirm-overwrite
                                                         file-part)
                                                        +modal-res-yes+))
                                               (setf need-full-render t))
                                              (t
                                               (set-browser-target-line
                                                target-line)
                                               (hal-console-set-cursor-vis 1)
                                               (setf *is-splash-screen*
                                                     prev-splash)
                                               (return-from run-browser-dialog
                                                 file-part)))))))))))
                         ((= k +key-left+)
                          (when (> input-pos 0)
                            (decf input-pos)
                            (render-browser-prompt saved-prompt-row
                                                   saved-left-pad
                                                   saved-box-width mode
                                                   input-buf input-pos
                                                   focus-grid)
                            (hal-console-flush)))
                         ((= k +key-right+)
                          (when (< input-pos (length input-buf))
                            (incf input-pos)
                            (render-browser-prompt saved-prompt-row
                                                   saved-left-pad
                                                   saved-box-width mode
                                                   input-buf input-pos
                                                   focus-grid)
                            (hal-console-flush)))
                         ((or (= k +key-home+) (= k +key-ctrl-a+))
                          (setf input-pos 0)
                          (render-browser-prompt saved-prompt-row
                                                 saved-left-pad
                                                 saved-box-width mode
                                                 input-buf input-pos
                                                 focus-grid)
                          (hal-console-flush))
                         ((or (= k +key-end+) (= k +key-ctrl-e+))
                          (setf input-pos (length input-buf))
                          (render-browser-prompt saved-prompt-row
                                                 saved-left-pad
                                                 saved-box-width mode
                                                 input-buf input-pos
                                                 focus-grid)
                          (hal-console-flush))
                         ((or (= k +key-up+) (= k +key-down+))
                          (when (> (length files) 0)
                            (setf focus-grid t
                                  need-full-render t)))
                         ((= k +key-bs+)
                          (when (> input-pos 0)
                            (setf input-buf
                                  (browser-buf-delete-char input-buf
                                                           (1- input-pos)))
                            (decf input-pos)
                            (render-browser-prompt saved-prompt-row
                                                   saved-left-pad
                                                   saved-box-width mode
                                                   input-buf input-pos
                                                   focus-grid)
                            (hal-console-flush)))
                         ((= k +key-del+)
                          (when (< input-pos (length input-buf))
                            (setf input-buf
                                  (browser-buf-delete-char input-buf input-pos))
                            (render-browser-prompt saved-prompt-row
                                                   saved-left-pad
                                                   saved-box-width mode
                                                   input-buf input-pos
                                                   focus-grid)
                            (hal-console-flush)))
                         ((and (>= k 32) (<= k 126))
                          (setf input-buf
                                (browser-buf-insert-char input-buf input-pos
                                                         (code-char k)))
                          (incf input-pos)
                          (render-browser-prompt saved-prompt-row
                                                 saved-left-pad
                                                 saved-box-width mode
                                                 input-buf input-pos
                                                 focus-grid)
                          (hal-console-flush)))))))))))))))

(defun ui-browser-open-dialog ()
  (run-browser-dialog 0 nil))

(defun ui-browser-save-dialog (&optional (prefill *current-filename*))
  (run-browser-dialog 1 (or prefill "")))

(defun ui-browser-insert-dialog ()
  (run-browser-dialog 2 nil))

(defun ui-browser-save-block-dialog ()
  (run-browser-dialog 3 nil))

(defun ui-browser-load-plugin-dialog ()
  (run-browser-dialog 4 nil))
