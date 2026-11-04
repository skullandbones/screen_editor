;;; plugin.lisp - Built-in plugins, Archetype D Plugin Palette, and Manager
(in-package :se-lisp)

(defun run-rot13-line ()
  (loop for i from 0 below (length *active-line-buf*) do
    (let* ((ch (aref *active-line-buf* i))
           (code (char-code ch)))
      (cond
        ((and (>= code (char-code #\a)) (<= code (char-code #\z)))
         (let ((n (+ (char-code #\a)
                     (mod (+ (- code (char-code #\a)) 13) 26))))
           (setf (aref *active-line-buf* i) (code-char n))))
        ((and (>= code (char-code #\A)) (<= code (char-code #\Z)))
         (let ((n (+ (char-code #\A)
                     (mod (+ (- code (char-code #\A)) 13) 26))))
           (setf (aref *active-line-buf* i) (code-char n)))))))
  (setf *active-line-dirty* t
        *file-modified* 1)
  (pack-line *cur-row*))

(defun run-word-count ()
  (pack-line *cur-row*)
  (let ((tot (get-total-lines))
        (words 0)
        (chars 0))
    (loop for r from 0 below tot do
      (let ((line (get-line-string r))
            (in-word nil))
        (incf chars (length line))
        (loop for ch across line do
          (if (or (char= ch #\Space) (char= ch #\Tab))
              (setf in-word nil)
              (unless in-word
                (setf in-word t)
                (incf words))))))
    (let ((msg (format nil "Lines: ~D  Words: ~D  Chars: ~D" tot words chars)))
      (modal-alert "Document Statistics" msg ""))))

(defun show-plugin-palette ()
  (multiple-value-bind (active-rows active-cols) (get-active-dims)
    (let* ((items (list (cons "ROT13" "Rotate letters by 13")
                        (cons "WORDCNT" "Document word, line, count")
                        (cons "BEAUTIFY" "Align Z80 assembly labels")))
           (width 50)
           (height (+ (length items) 6))
           (top (if (> active-rows height)
                    (1+ (floor (- active-rows height) 2))
                    1))
           (left (if (> active-cols width)
                     (1+ (floor (- active-cols width) 2))
                     1))
           (selected-idx 0))
      (hal-console-set-cursor-vis 0)
      (loop
        (modal-draw-frame top left width height "Plugin Palette")
        (modal-draw-row-centered (+ top 3) left width
                                 "Select a plugin to execute:")
        (loop for i from 0 below (length items) do
          (let* ((it (nth i items))
                 (name (car it))
                 (desc (cdr it))
                 (prefix (if (= i selected-idx) "> " "  "))
                 (entry (format nil "~A~D. ~8A - ~A" prefix (1+ i) name desc)))
            (modal-draw-row-left (+ top 4 i) left width
                                 (format nil "  ~A" entry))))
        (modal-draw-row-centered (+ top (+ 4 (length items))) left width
                                 "[Up/Down]=Select [Enter]=Run [ESC]=Cancel")
        (hal-console-flush)
        (let ((k (hal-keyboard-wait-key)))
          (cond
            ((or (= k +key-esc+) (= k +key-ctrl-p+)
                 (= k (char-code #\q)) (= k (char-code #\Q)))
             (when (zerop *is-splash-screen*)
               (render-all-lines))
             (return))
            ((= k +key-up+)
             (setf selected-idx (mod (1- selected-idx) (length items))))
            ((= k +key-down+)
             (setf selected-idx (mod (1+ selected-idx) (length items))))
            ((or (= k +key-enter+)
                 (= k (char-code #\1))
                 (= k (char-code #\2))
                 (= k (char-code #\3)))
             (let ((idx (if (= k +key-enter+)
                            selected-idx
                            (- k (char-code #\1)))))
               (when (zerop *is-splash-screen*)
                 (render-all-lines))
               (case idx
                 (0 (run-rot13-line))
                 (1 (run-word-count))
                 (2 (beautify-assembly-buffer)))
               (when (zerop *is-splash-screen*)
                 (render-all-lines))
               (return)))))))))

(defun plugin-manager-ui ()
  (let ((prev-splash *is-splash-screen*))
    (setf *is-splash-screen* 1)
    (hal-console-set-cursor-vis 0)
    (let ((lines (list "          Installed Plugin Subsystem"
                       ""
                       "  Slot 0 : WORDCNT  (Document Statistics) [Active]"
                       "  Slot 1 : ROT13    (ROT13 Cipher)        [Active]"
                       "  Slot 2 : BEAUTIFY (Z80 Formatter)       [Active]"
                       "  Slot 3 : [Empty Slot]"
                       ""
                       "  Status : Builtin Linux 64-Bit Subsystem"
                       "  Notice : All core plugins are permanently resident."
                       ""
                       "              Press any key to return")))
      (loop
        (render-centered-text-block lines 54)
        (let ((k (hal-keyboard-wait-key)))
          (when (= k +key-ctrl-p+)
            (show-plugin-palette)
            (return)))
        (return)))
    (clear-screen)
    (setf *is-splash-screen* prev-splash)
    (when (zerop prev-splash)
      (hal-console-set-cursor-vis 1)
      (render-all-lines))))
