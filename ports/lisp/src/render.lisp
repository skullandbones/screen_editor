;;; render.lisp - Screen rendering, status bar, and Tier 1 workspaces
(in-package :se-lisp)

(declaim (ftype (function () t) show-plugin-palette))
(declaim (ftype (function (string string) t) modal-notify-status))
(declaim (ftype (function () t) editor-apply-winch))
(declaim (ftype (function () t) constrain-cursor-viewport))
(declaim (ftype (function (integer) t) editor-jump-to-line))
(declaim (ftype (function () t) plugin-manager-ui))
(declaim (ftype (function () t) modal-confirm-save-changes))
(declaim (ftype (function () t) modal-goto-line))
(declaim (ftype (function () t) ui-browser-open-dialog))
(declaim (ftype (function (&optional t) t) ui-browser-save-dialog))
(declaim (ftype (function () t) show-about-screen))
(declaim (ftype (function () t) show-config-screen))
(declaim (ftype (function () t) show-mem-info-screen))

(defun clear-screen ()
  (hal-console-clear)
  (hal-console-flush))

(defparameter *is-splash-screen* 0)

(defun get-is-splash-screen ()
  *is-splash-screen*)

(defun set-is-splash-screen (val)
  (setf *is-splash-screen* val))

(defun locate-cursor ()
  (when (/= *is-splash-screen* 0)
    (return-from locate-cursor nil))
  (multiple-value-bind (active-rows active-cols active-text-rows)
      (get-active-dims-with-text)
    (declare (ignore active-rows))
    (let* ((screen-row (1+ (- *cur-row* *view-top-row*)))
           (vis-col (calc-visual-col))
           (screen-col (1+ (- vis-col *view-left-col*))))
      (when (< screen-row 1) (setf screen-row 1))
      (when (> screen-row active-text-rows) (setf screen-row active-text-rows))
      (when (< screen-col 1) (setf screen-col 1))
      (when (> screen-col active-cols) (setf screen-col active-cols))
      (hal-console-locate screen-row screen-col))))

(defun render-line (doc-row)
  (multiple-value-bind (active-rows active-cols active-text-rows)
      (get-active-dims-with-text)
    (declare (ignore active-rows))
    (when (< doc-row *view-top-row*)
      (return-from render-line nil))
    (let ((rel (- doc-row *view-top-row*)))
      (when (>= rel active-text-rows)
        (return-from render-line nil))
      (let ((screen-row (1+ rel))
            (tot-lines (get-total-lines)))
        (when (>= doc-row tot-lines)
          (hal-console-set-attr +attr-normal+)
          (hal-console-locate screen-row 1)
          (hal-console-putc #\~)
          (hal-console-clear-eol)
          (return-from render-line nil))
        (hal-console-locate screen-row 1)
        (let* ((text (get-line-string doc-row))
               (line-len (length text))
               (tw (if (zerop *tab-width*) 8 *tab-width*))
               (max-vis active-cols)
               (pan-left *view-left-col*)
               (vis-col 0)
               (printed 0)
               (in-inv nil)
               (blk-off (= *block-mode* +block-mode-off+))
               (row-in-blk (is-line-in-block doc-row))
               (is-80-col (= active-cols 80))
               (view-right (+ pan-left active-cols)))
          (loop for i from 0 below line-len do
            (when (>= printed max-vis)
              (return))
            (let* ((ch (char text i))
                   (want-blk-inv (and (not blk-off)
                                      row-in-blk
                                      (is-char-in-block doc-row i))))
              (if (char= ch #\Tab)
                  (let ((spaces (- tw (mod vis-col tw))))
                    (loop for s from 0 below spaces do
                      (when (>= printed max-vis)
                        (return))
                      (when (>= vis-col pan-left)
                        (let* ((cont-hl (and is-80-col
                                             blk-off
                                             (= vis-col (1- view-right))
                                             (or (< (1+ s) spaces)
                                                 (< (1+ i) line-len))))
                               (want-inv (or want-blk-inv cont-hl)))
                          (if want-inv
                              (unless in-inv
                                (hal-console-set-attr +attr-inverse+)
                                (setf in-inv t))
                              (when in-inv
                                (hal-console-set-attr +attr-normal+)
                                (setf in-inv nil)))
                          (hal-console-putc #\Space)
                          (incf printed)))
                      (incf vis-col)))
                  (progn
                    (when (>= vis-col pan-left)
                      (let* ((cont-hl (and is-80-col
                                           blk-off
                                           (= vis-col (1- view-right))
                                           (< (1+ i) line-len)))
                             (want-inv (or want-blk-inv cont-hl)))
                        (if want-inv
                            (unless in-inv
                              (hal-console-set-attr +attr-inverse+)
                              (setf in-inv t))
                            (when in-inv
                              (hal-console-set-attr +attr-normal+)
                              (setf in-inv nil)))
                        (hal-console-putc ch)
                        (incf printed)))
                    (incf vis-col)))))
          (when in-inv
            (hal-console-set-attr +attr-normal+))
          (when (< printed max-vis)
            (hal-console-clear-eol)))))))

(defun render-status-bar ()
  (multiple-value-bind (active-rows active-cols active-text-rows)
      (get-active-dims-with-text)
    (declare (ignore active-text-rows))
    (let* ((base-name (if (or (null *current-filename*)
                              (zerop (length *current-filename*)))
                          "(Untitled)"
                          (let* ((p *current-filename*)
                                 (slash (position #\/ p :from-end t)))
                            (if slash (subseq p (1+ slash)) p))))
           (raw-name (cond
                       ((/= *file-modified* 0)
                        (let ((nm (if (> (length base-name) 13)
                                      (subseq base-name 0 13)
                                      base-name)))
                          (concatenate 'string nm "*")))
                       ((> (length base-name) 14)
                        (subseq base-name 0 14))
                       (t base-name)))
           (geom-str (cond
                       ((and (= active-cols 120) (= active-rows 40))
                        "120x40")
                       ((and (= active-cols 80) (= active-rows 24))
                        " 80x24")
                       (t
                        (format nil "~3Dx~2D" active-cols active-rows))))
           (fmt-str (cond
                      ((/= *is-loading* 0) "     ")
                      ((= *file-format* +fmt-cpm+) "CP/M ")
                      (t "Linux")))
           (field4 ""))
      (cond
        ((/= *is-splash-screen* 0)
         (setf field4 ""))
        ((= *block-mode* +block-mode-selecting+)
         (multiple-value-bind (sr sc er ec) (get-norm-bounds)
           (if (= sr er)
               (let ((chars (max 0 (- ec sc))))
                 (setf field4 (format nil "Sel: ~D ~A" chars
                                      (if (= chars 1) "char" "chars"))))
               (let* ((diff (- er sr))
                      (lines (cond ((> ec 0) (1+ diff))
                                   ((zerop diff) 1)
                                   (t diff))))
                 (setf field4 (format nil "Sel: ~D ~A" lines
                                      (if (= lines 1) "line" "lines")))))))
        ((= *block-mode* +block-mode-solidified+)
         (multiple-value-bind (sr sc er ec) (get-norm-bounds)
           (if (= sr er)
               (let ((chars (max 0 (- ec sc))))
                 (setf field4 (if (= chars 1)
                                  "Block: 1 char"
                                  (if (>= chars 100)
                                      (format nil "Block: ~Dc" chars)
                                      (format nil "Block: ~D chars" chars)))))
               (let* ((diff (- er sr))
                      (lines (cond ((> ec 0) (1+ diff))
                                   ((zerop diff) 1)
                                   (t diff))))
                 (setf field4 (if (= lines 1)
                                  "Block: 1 line"
                                  (if (>= lines 100)
                                      (format nil "Block: ~DL" lines)
                                      (format nil "Block: ~D lines"
                                              lines))))))))
        ((> *view-left-col* 0)
         (setf field4 (format nil "[Pan +~D]" *view-left-col*)))
        ((zerop *insert-mode*)
         (setf field4 "Overwrite mode"))
        (t
         (setf field4 "^K: Editor keys")))
      (let* ((vis-col (min 999 (calc-visual-col)))
             (cur-line (min 9999 (1+ *cur-row*)))
             (tot-disp (min 9999 (max 1 (get-total-lines))))
             (field5 (if (/= *is-loading* 0)
                         "Line    1/---- Col   0"
                         (format nil "Line ~4D/~4A Col ~3A"
                                 cur-line
                                 (format nil "~D" tot-disp)
                                 (format nil "~D" vis-col))))
             (f1 (if (> (length raw-name) 14) (subseq raw-name 0 14) raw-name))
             (f2 (if (> (length geom-str) 6) (subseq geom-str 0 6) geom-str))
             (f3 (if (> (length fmt-str) 5) (subseq fmt-str 0 5) fmt-str))
             (f4 (if (> (length field4) 15) (subseq field4 0 15) field4))
             (f5 (if (> (length field5) 22) (subseq field5 0 22) field5))
             (core (format nil
                           "| ~14A | ~6A | ~5A | ~15A | ~22A |"
                           f1 f2 f3 f4 f5))
             (core-len (length core))
             (left-pad (if (> active-cols core-len)
                           (floor (- active-cols core-len) 2)
                           0))
             (right-pad (max 0 (- active-cols (+ core-len left-pad))))
             (full-bar (format nil "~v@A~A~vA" left-pad "" core right-pad "")))
        (when (> (length full-bar) active-cols)
          (setf full-bar (subseq full-bar 0 active-cols)))
        (hal-console-locate active-rows 1)
        (hal-console-set-attr +attr-inverse+)
        (hal-console-puts full-bar)
        (hal-console-set-attr +attr-normal+)))))

(defun render-all-lines ()
  (multiple-value-bind (active-rows active-cols active-text-rows)
      (get-active-dims-with-text)
    (declare (ignore active-rows active-cols))
    (loop for r from 0 below active-text-rows do
      (render-line (+ *view-top-row* r)))
    (render-status-bar)
    (locate-cursor)
    (hal-console-flush)))

(defun render-centered-text-block (lines block-width)
  (multiple-value-bind (active-rows active-cols) (get-active-dims)
    (let* ((avail-rows (max 1 (1- active-rows)))
           (line-count (length lines))
           (top-row (if (> avail-rows line-count)
                        (1+ (floor (- avail-rows line-count) 2))
                        1))
           (bw block-width)
           (left-col (if (> active-cols bw)
                         (max 2 (1+ (floor (- active-cols bw) 2)))
                         2)))
      (hal-console-clear)
      (loop for r from 1 to avail-rows do
        (hal-console-locate r 1)
        (hal-console-putc #\~)
        (when (and (>= r top-row) (< r (+ top-row line-count)))
          (let ((line (nth (- r top-row) lines)))
            (cond
              ((or (string= line "=") (string= line "-"))
               (let ((ch (char line 0)))
                 (loop for i from 1 below active-cols do
                   (hal-console-putc ch))))
              ((and line (> (length line) 0))
               (hal-console-locate r left-col)
               (hal-console-puts line)))))
        (hal-console-clear-eol))
      (render-status-bar)
      (hal-console-flush))))

;;; Splash Screen (UI_UX_DESIGN.md Section 15.1)

(defun get-splash-lines ()
  (let ((screen-line (case *screen-mode*
                       (1 "Active Screen : [120x40 (Modern Default)]")
                       (2 "Active Screen : [Native (Dynamic Console)]")
                       (otherwise
                        "Active Screen : [80x24 (Classic Terminal)]")))
        (ram-line "RAM Drive     : [None Detected]")
        (plug-line "Plugin System : [Builtin]")
        (lines-line (if (zerop *lines-mode*)
                        "Max Lines     : [16,384 lines]"
                        "Max Lines     : [32,768 lines]")))
    (list
     "           SE - Screen Editor"
     ""
     "  type   [E]  or  [Enter] to edit"
     "  type   [N]              to new file"
     "  type   [O]  or  [^O]    to open file"
     "  type   [S]  or  [^S]    to save file"
     "  type   [W]  or  [^W]    to close file"
     "  type   [L]  or  [^L]    to goto line"
     "  type   [A]              for about"
     "  type   [M]              for memory info"
     "  type   [P]              for plugins"
     "  type   [^P]             for context plugin menu"
     "  type   [C]              to configure"
     "  type   [1]              set 80x24"
     "  type   [2]              set 120x40"
     "  type   [3]              set native"
     "  type   [Q]  or  [^Q]    to exit"
     ""
     screen-line
     ram-line
     plug-line
     lines-line)))

(defun show-splash-screen ()
  (setf *is-splash-screen* 1)
  (hal-console-set-cursor-vis 0)
  (let ((need-render t))
    (loop
      (when *resize-pending*
        (setf *resize-pending* nil)
        (clear-screen)
        (editor-apply-winch)
        (setf need-render t))
      (when need-render
        (let ((splash-lines (get-splash-lines)))
          (render-centered-text-block splash-lines 40))
        (setf need-render nil))
      (let ((k (hal-keyboard-get-key)))
        (when (> k 0)
          (cond
            ((or (= k (char-code #\e)) (= k (char-code #\E))
                 (= k +key-enter+))
             (constrain-cursor-viewport)
             (clear-screen)
             (hal-console-set-cursor-vis 1)
             (setf *is-splash-screen* 0)
             (render-all-lines)
             (return))
            ((or (= k (char-code #\n)) (= k (char-code #\N)))
             (buffer-reset-empty)
             (clear-screen)
             (hal-console-set-cursor-vis 1)
             (setf *is-splash-screen* 0)
             (render-all-lines)
             (return))
            ((or (= k (char-code #\w)) (= k (char-code #\W))
                 (= k +key-ctrl-w+))
             (when (/= (modal-confirm-save-changes) +modal-res-cancel+)
               (buffer-reset-empty))
             (setf *is-splash-screen* 1)
             (hal-console-set-cursor-vis 0)
             (setf need-render t))
            ((or (= k (char-code #\l)) (= k (char-code #\L))
                 (= k +key-ctrl-l+))
             (if (modal-goto-line)
                 (progn
                   (clear-screen)
                   (hal-console-set-cursor-vis 1)
                   (setf *is-splash-screen* 0)
                   (render-all-lines)
                   (return))
                 (progn
                   (setf *is-splash-screen* 1)
                   (hal-console-set-cursor-vis 0)
                   (setf need-render t))))
            ((= k (char-code #\1))
             (clear-screen)
             (setf *screen-mode* +mode-80x24+)
             (set-active-dims 24 80)
             (constrain-cursor-viewport)
             (setf need-render t))
            ((= k (char-code #\2))
             (clear-screen)
             (setf *screen-mode* +mode-120x40+)
             (set-active-dims 40 120)
             (constrain-cursor-viewport)
             (setf need-render t))
            ((= k (char-code #\3))
             (clear-screen)
             (setf *screen-mode* +mode-native+)
             (editor-apply-winch)
             (setf need-render t))
            ((or (= k (char-code #\q)) (= k (char-code #\Q))
                 (= k +key-ctrl-q+))
             (if (/= *file-modified* 0)
                 (progn
                   (constrain-cursor-viewport)
                   (clear-screen)
                   (setf *is-splash-screen* 0)
                   (hal-console-set-cursor-vis 1)
                   (render-all-lines)
                   (if (/= (modal-confirm-save-changes) +modal-res-cancel+)
                       (progn
                         (setf *exit-flag* 1)
                         (return))
                       (progn
                         (render-all-lines)
                         (return))))
                 (progn
                   (setf *exit-flag* 1)
                   (return))))
            ((or (= k (char-code #\m)) (= k (char-code #\M)))
             (show-mem-info-screen)
             (setf *is-splash-screen* 1)
             (hal-console-set-cursor-vis 0)
             (setf need-render t))
            ((or (= k (char-code #\c)) (= k (char-code #\C)))
             (show-config-screen)
             (setf *is-splash-screen* 1)
             (hal-console-set-cursor-vis 0)
             (setf need-render t))
            ((or (= k (char-code #\a)) (= k (char-code #\A)))
             (show-about-screen)
             (setf *is-splash-screen* 1)
             (hal-console-set-cursor-vis 0)
             (setf need-render t))
            ((or (= k (char-code #\p)) (= k (char-code #\P)))
             (plugin-manager-ui)
             (setf *is-splash-screen* 1)
             (hal-console-set-cursor-vis 0)
             (setf need-render t))
            ((= k +key-ctrl-p+)
             (show-plugin-palette)
             (setf *is-splash-screen* 1)
             (hal-console-set-cursor-vis 0)
             (setf need-render t))
            ((or (= k (char-code #\o)) (= k (char-code #\O))
                 (= k +key-ctrl-o+))
             (when (/= (modal-confirm-save-changes) +modal-res-cancel+)
               (let ((fname (ui-browser-open-dialog)))
                 (when (> (length fname) 0)
                   (when (zerop (file-load fname))
                     (let ((tgt *browser-target-line*))
                       (when (> tgt 0)
                         (setf *browser-target-line* 0)
                         (editor-jump-to-line tgt)))
                     (clear-screen)
                     (setf *is-splash-screen* 0)
                     (hal-console-set-cursor-vis 1)
                     (render-all-lines)
                     (return)))))
             (setf *is-splash-screen* 1)
             (hal-console-set-cursor-vis 0)
             (setf need-render t))
            ((or (= k (char-code #\s)) (= k (char-code #\S))
                 (= k +key-ctrl-s+))
             (let ((fname (ui-browser-save-dialog)))
               (when (> (length fname) 0)
                 (pack-line *cur-row*)
                 (when (zerop (file-save fname *file-format*))
                   (modal-notify-status "Save Complete"
                                        "Document saved to disk."))))
             (setf *is-splash-screen* 1)
             (hal-console-set-cursor-vis 0)
             (setf need-render t))))))))

(defun show-about-screen ()
  (let ((prev-splash *is-splash-screen*))
    (setf *is-splash-screen* 1)
    (hal-console-set-cursor-vis 0)
    (let ((about-lines (list
                        "               SE - Screen Editor"
                        "       version 1.2.1 (2026-11-04) (Lisp)"
                        "                 by Dean Jenkins"
                        ""
                        "  Google Antigravity 2.26.0 & Gemini 3.8 FLASH"
                        ""
                        "   Open source software under the MIT License"
                        ""
                        "            Press any key to continue")))
      (loop
        (render-centered-text-block about-lines 48)
        (let ((k (hal-keyboard-wait-key)))
          (if (= k +key-ctrl-p+)
              (show-plugin-palette)
              (return)))))
    (hal-console-clear)
    (setf *is-splash-screen* prev-splash)
    (when (zerop prev-splash)
      (hal-console-set-cursor-vis 1)
      (render-all-lines))))

(defun show-help-screen ()
  (let ((prev-splash *is-splash-screen*))
    (setf *is-splash-screen* 1)
    (hal-console-set-cursor-vis 0)
    (let ((help-lines
            (list
             "="
             "                               EDITOR MODE KEYS"
             "="
             "  FILE & SYSTEM:"
             (concatenate 'string
                          "    Ctrl+O           Open file screen        "
                          "Ctrl+S          Save file screen")
             (concatenate 'string
                          "    Ctrl+W           Close file to splash    "
                          "Ctrl+Q          Quit to OS")
             (concatenate 'string
                          "    Ctrl+K           Help / Solidify block   "
                          "Ctrl+P          Plugins pop-up")
             "    Ctrl+Y           Beautify text"
             "  NAVIGATION & SEARCH:"
             (concatenate 'string
                          "    Arrow Keys       Move Up/Down/Left/Right "
                          "Ctrl+A / Home   Start of line")
             (concatenate 'string
                          "    Ctrl+U / PgUp    Page Up                 "
                          "Ctrl+E / End    End of line")
             (concatenate 'string
                          "    Ctrl+V / PgDn    Page Down               "
                          "Ctrl+T / ^Home  Top of file")
             (concatenate 'string
                          "    Ctrl+L           Goto line number        "
                          "Ctrl+G / ^End   Bottom of file")
             (concatenate 'string
                          "    Ctrl+F           Find text               "
                          "Ctrl+N          Find next")
             (concatenate 'string
                          "    Ctrl+R           Search and Replace      "
                          "Ctrl+I / Tab    Toggle find case")
             "  EDITING & BLOCK:"
             (concatenate 'string
                          "    Insert           Toggle Insert/Overwrite "
                          "Enter           New line / Lock")
             (concatenate 'string
                          "    ASCII 32..126    Insert/Overwrite text   "
                          "Backspace       Delete left / join")
             (concatenate 'string
                          "    Delete / Ctrl+D  Delete char or block    "
                          "Ctrl+B          Start/Toggle block")
             (concatenate 'string
                          "    Ctrl+C / Ctrl+X  Copy / Move block       "
                          "ESC             Clear block")
             "-"
             "                          Press any key to continue")))
      (loop
        (render-centered-text-block help-lines 78)
        (let ((k (hal-keyboard-wait-key)))
          (if (= k +key-ctrl-p+)
              (show-plugin-palette)
              (return)))))
    (hal-console-clear)
    (setf *is-splash-screen* prev-splash)
    (when (zerop prev-splash)
      (hal-console-set-cursor-vis 1)
      (render-all-lines))))

(defun show-mem-info-screen ()
  (let ((prev-splash *is-splash-screen*))
    (setf *is-splash-screen* 1)
    (hal-console-set-cursor-vis 0)
    (pack-line *cur-row*)
    (let* ((tot-lines (get-total-lines))
           (doc-bytes 0))
      (loop for r from 0 below tot-lines do
        (incf doc-bytes (get-line-len r)))
      (let ((lines
              (list
               "              SE - Extended Memory Map"
               ""
               "  Host Platform       : Linux 64-bit (Common Lisp / SBCL)"
               "  Target Architecture : x86_64 / Native"
               (format nil "  Document Lines      : ~D lines" tot-lines)
               (format nil "  Document Text Size  : ~D bytes" doc-bytes)
               "  Line Slot Capacity  : Dynamic (Virtual Heap)"
               "  Active Line Buffer  : 1,000 bytes max"
               "  Plugin Architecture : 64-Bit Builtin System"
               ""
               "            Press any key to continue")))
        (loop
          (render-centered-text-block lines 48)
          (let ((k (hal-keyboard-wait-key)))
            (if (= k +key-ctrl-p+)
                (show-plugin-palette)
                (return))))))
    (hal-console-clear)
    (setf *is-splash-screen* prev-splash)
    (when (zerop prev-splash)
      (hal-console-set-cursor-vis 1)
      (render-all-lines))))

(defparameter *config-saved-flag* nil)

(defun get-config-lines ()
  (let* ((status-val (if *config-saved-flag*
                         "[Saved to local drive (SE.CFG)]"
                         "[Default (No SE.CFG found)]"))
         (geom-val (case *screen-mode*
                     (1 "[120x40 (Modern Default)]")
                     (2 "[Native (Dynamic Console)]")
                     (otherwise "[80x24 (Classic Terminal)]")))
         (ram-val (case *ramdrive-mode*
                    (0 "[Overwrite]")
                    (2 "[Hibernate]")
                    (otherwise "[Protected]")))
         (lines-val (if (= *lines-mode* 1)
                        "[32K (32,768 Lines)]"
                        "[16K (16,384 Lines)]"))
         (tab-val (if (= *tab-width* 8)
                      "[8 Spaces (Default)]"
                      "[4 Spaces]"))
         (plug-val "[Builtin]"))
    (list
     "          SE - Screen Editor Configuration"
     ""
     (format nil "Config Status      : ~A" status-val)
     ""
     (format nil "1. Screen Geometry : ~A" geom-val)
     (format nil "2. RAM Drive Mode   : ~A" ram-val)
     (format nil "3. Max Doc Lines   : ~A" lines-val)
     (format nil "4. Tab Width       : ~A" tab-val)
     (format nil "5. Plugin Manager  : ~A" plug-val)
     ""
     "   [1-5]=Toggle Option   [S]=Save Config   [ESC]=Exit")))

(defun show-config-screen ()
  (let ((prev-splash *is-splash-screen*))
    (setf *is-splash-screen* 1
          *config-saved-flag* nil)
    (hal-console-set-cursor-vis 0)
    (loop
      (let ((lines (get-config-lines)))
        (render-centered-text-block lines 59)
        (let ((k (hal-keyboard-wait-key)))
          (cond
            ((= k (char-code #\1))
             (setf *screen-mode* (if (= *screen-mode* +mode-80x24+)
                                     +mode-120x40+
                                     +mode-80x24+))
             (if (= *screen-mode* +mode-120x40+)
                 (set-active-dims 40 120)
                 (set-active-dims 24 80))
             (constrain-cursor-viewport)
             (clear-screen))
            ((= k (char-code #\2))
             (setf *ramdrive-mode* (case *ramdrive-mode*
                                     (0 2)
                                     (2 1)
                                     (otherwise 0))))
            ((= k (char-code #\3))
             (setf *lines-mode* (if (= *lines-mode* 0) 1 0)))
            ((= k (char-code #\4))
             (setf *tab-width* (if (= *tab-width* 8) 4 8)))
            ((= k (char-code #\5))
             (setf *plugin-mode* (mod (1+ *plugin-mode*) 3)))
            ((or (= k (char-code #\s)) (= k (char-code #\S)))
             (config-save)
             (setf *config-saved-flag* t))
            ((or (= k +key-esc+) (= k +key-enter+)
                 (= k (char-code #\q)) (= k (char-code #\Q)))
             (hal-console-clear)
             (setf *is-splash-screen* prev-splash)
             (when (zerop prev-splash)
               (hal-console-set-cursor-vis 1)
               (render-all-lines))
             (return))
            ((= k +key-ctrl-p+)
             (show-plugin-palette))))))))
