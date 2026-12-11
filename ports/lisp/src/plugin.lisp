;;; plugin.lisp - Dynamic .so plugin loader, Host API, and Manager
;;; Conforms strictly to src/include/se_plugin_abi.h and docs/UI_UX_DESIGN.md.
(in-package :se-lisp)

;;; POSIX Dynamic Linker Routines

(sb-alien:define-alien-routine ("dlopen" c-dlopen) (* t)
  (filename (sb-alien:c-string))
  (flags sb-alien:int))

(sb-alien:define-alien-routine ("dlsym" c-dlsym) (* t)
  (handle (* t))
  (symbol (sb-alien:c-string)))

(sb-alien:define-alien-routine ("dlclose" c-dlclose) sb-alien:int
  (handle (* t)))

(sb-alien:define-alien-routine ("dlerror" c-dlerror) (sb-alien:c-string))

;;; Foreign ABI Struct Types (64-Bit System V ABI)

(sb-alien:define-alien-type se-host-api
  (sb-alien:struct nil
    (struct-size (sb-alien:unsigned 32))
    (abi-version (sb-alien:unsigned 16))
    (reserved (sb-alien:unsigned 16))
    (fetch-line (* t))
    (store-line (* t))
    (insert-line (* t))
    (delete-line (* t))
    (clear-document (* t))
    (get-total-lines (* t))
    (active-line-buf (* sb-alien:char))
    (active-line-len (* (sb-alien:unsigned 16)))
    (cur-doc-row (* (sb-alien:unsigned 16)))
    (cur-col (* (sb-alien:unsigned 16)))
    (doc-modified (* (sb-alien:unsigned 8)))
    (get-cursor (* t))
    (set-cursor (* t))
    (get-geometry (* t))
    (putc (* t))
    (print-str (* t))
    (get-key (* t))
    (check-key (* t))
    (locate (* t))
    (hide-cursor (* t))
    (show-cursor (* t))
    (set-status-msg (* t))
    (redraw-screen (* t))
    (render-status-bar (* t))
    (modal-alert (* t))
    (modal-confirm (* t))
    (get-block-bounds (* t))
    (get-doc-filename (* t))
    (save-file-dialog (* t))))

(sb-alien:define-alien-type se-plugin-desc
  (sb-alien:struct nil
    (magic (sb-alien:unsigned 32))
    (abi-version (sb-alien:unsigned 16))
    (capabilities (sb-alien:unsigned 16))
    (name (sb-alien:array sb-alien:char 16))
    (description (sb-alien:array sb-alien:char 48))
    (execute (* (sb-alien:function sb-alien:int (* se-host-api) (* t))))
    (about (* (sb-alien:function sb-alien:int (* se-host-api) (* t))))
    (config (* (sb-alien:function sb-alien:int (* se-host-api) (* t))))
    (vfs-dispatch (* (sb-alien:function sb-alien:int (* se-host-api) (* t))))))

;;; Host API State Buffers

(defparameter *host-api-alien* nil)
(defparameter *host-active-line-buf* nil)
(defparameter *host-active-line-len* nil)
(defparameter *host-cur-doc-row* nil)
(defparameter *host-cur-col* nil)
(defparameter *host-doc-modified* nil)
(defparameter *host-filename-buf* nil)

;;; Host API Callbacks Bridging to Editor State

(sb-alien:define-alien-callable host-fetch-line (sb-alien:unsigned 16)
    ((row (sb-alien:unsigned 16))
     (dest (* sb-alien:char))
     (max-len sb-alien:size-t))
  (if (or (sb-alien:null-alien dest) (<= max-len 0)
          (>= row (get-total-lines)))
      0
      (let* ((str (get-line-string row))
             (len (min (length str) (1- max-len))))
        (loop for i from 0 below len do
          (setf (sb-alien:deref dest i) (char-code (char str i))))
        (setf (sb-alien:deref dest len) 0)
        len)))

(sb-alien:define-alien-callable host-store-line sb-alien:int
    ((row (sb-alien:unsigned 16))
     (src (sb-alien:c-string)))
  (if (or (>= row (get-total-lines)) (null src))
      -1
      (progn
        (buffer-store-line row src)
        (setf (sb-alien:deref *host-doc-modified*) 1)
        0)))

(sb-alien:define-alien-callable host-insert-line sb-alien:int
    ((row (sb-alien:unsigned 16))
     (src (sb-alien:c-string)))
  (if (or (> row (get-total-lines)) (null src))
      -1
      (progn
        (buffer-insert-line row src)
        (setf (sb-alien:deref *host-cur-doc-row*) *cur-row*
              (sb-alien:deref *host-doc-modified*) 1)
        0)))

(sb-alien:define-alien-callable host-delete-line sb-alien:int
    ((row (sb-alien:unsigned 16)))
  (if (>= row (get-total-lines))
      -1
      (progn
        (buffer-delete-line row)
        (setf (sb-alien:deref *host-cur-doc-row*) *cur-row*
              (sb-alien:deref *host-doc-modified*) 1)
        0)))

(sb-alien:define-alien-callable host-clear-document sb-alien:void ()
  (buffer-reset-empty)
  (setf (sb-alien:deref *host-cur-doc-row*) 0
        (sb-alien:deref *host-cur-col*) 0
        (sb-alien:deref *host-active-line-len*) 0
        (sb-alien:deref *host-doc-modified*) 0
        (sb-alien:deref *host-active-line-buf* 0) 0))

(sb-alien:define-alien-callable host-get-total-lines (sb-alien:unsigned 16) ()
  (get-total-lines))

(sb-alien:define-alien-callable host-get-cursor sb-alien:void
    ((row (* (sb-alien:unsigned 16)))
     (col (* (sb-alien:unsigned 16))))
  (unless (sb-alien:null-alien row)
    (setf (sb-alien:deref row) *cur-row*))
  (unless (sb-alien:null-alien col)
    (setf (sb-alien:deref col) *cur-col*)))

(sb-alien:define-alien-callable host-set-cursor sb-alien:void
    ((row (sb-alien:unsigned 16))
     (col (sb-alien:unsigned 16)))
  (pack-line *cur-row*)
  (let ((tot (get-total-lines)))
    (setf *cur-row* (max 0 (min (1- tot) row))))
  (unpack-line *cur-row*)
  (setf *cur-col* (max 0 (min (length *active-line-buf*) col)))
  (let ((len (min (length *active-line-buf*) 1023)))
    (loop for i from 0 below len do
      (setf (sb-alien:deref *host-active-line-buf* i)
            (char-code (char *active-line-buf* i))))
    (setf (sb-alien:deref *host-active-line-buf* len) 0
          (sb-alien:deref *host-active-line-len*) len
          (sb-alien:deref *host-cur-doc-row*) *cur-row*
          (sb-alien:deref *host-cur-col*) *cur-col*)))

(sb-alien:define-alien-callable host-get-geometry sb-alien:void
    ((rows (* (sb-alien:unsigned 8)))
     (cols (* (sb-alien:unsigned 8))))
  (multiple-value-bind (r c) (get-active-dims)
    (unless (sb-alien:null-alien rows)
      (setf (sb-alien:deref rows) r))
    (unless (sb-alien:null-alien cols)
      (setf (sb-alien:deref cols) c))))

(sb-alien:define-alien-callable host-putc sb-alien:void
    ((ch sb-alien:char))
  (hal-console-putc (code-char (logand ch #xFF))))

(sb-alien:define-alien-callable host-print-str sb-alien:void
    ((str (sb-alien:c-string)))
  (when str
    (hal-console-puts str)))

(sb-alien:define-alien-callable host-get-key sb-alien:int ()
  (let ((k (hal-keyboard-get-key)))
    (cond
      ((= k +key-up+) 256)
      ((= k +key-down+) 257)
      ((= k +key-left+) 258)
      ((= k +key-right+) 259)
      ((= k +key-home+) 260)
      ((= k +key-end+) 261)
      ((= k +key-pgup+) 262)
      ((= k +key-pgdn+) 263)
      ((= k +key-ins+) 264)
      ((= k +key-del+) 127)
      (t k))))

(sb-alien:define-alien-callable host-check-key sb-alien:int ()
  (hal-keyboard-check-key))

(sb-alien:define-alien-callable host-locate sb-alien:void
    ((row (sb-alien:unsigned 8))
     (col (sb-alien:unsigned 8)))
  (hal-console-locate row col))

(sb-alien:define-alien-callable host-hide-cursor sb-alien:void ()
  (hal-console-set-cursor-vis 0))

(sb-alien:define-alien-callable host-show-cursor sb-alien:void ()
  (hal-console-set-cursor-vis 1))

(sb-alien:define-alien-callable host-set-status-msg sb-alien:void
    ((msg (sb-alien:c-string)))
  (when msg nil))

(sb-alien:define-alien-callable host-redraw-screen sb-alien:void ()
  (clear-screen)
  (render-all-lines))

(sb-alien:define-alien-callable host-render-status-bar sb-alien:void ()
  (render-status-bar))

(sb-alien:define-alien-callable host-modal-alert sb-alien:void
    ((title (sb-alien:c-string))
     (msg1 (sb-alien:c-string))
     (msg2 (sb-alien:c-string)))
  (modal-alert (or title "") (or msg1 "") (or msg2 "")))

(sb-alien:define-alien-callable host-modal-confirm sb-alien:int
    ((title (sb-alien:c-string))
     (msg (sb-alien:c-string))
     (btn1 (sb-alien:c-string))
     (btn2 (sb-alien:c-string)))
  (when (and btn1 btn2) nil)
  (modal-confirm (or title "") (or msg "") ""))

(sb-alien:define-alien-callable host-get-block-bounds sb-alien:int
    ((r1 (* (sb-alien:unsigned 16)))
     (c1 (* (sb-alien:unsigned 16)))
     (r2 (* (sb-alien:unsigned 16)))
     (c2 (* (sb-alien:unsigned 16))))
  (if (= *block-mode* +block-mode-off+)
      0
      (multiple-value-bind (sr sc er ec) (get-norm-bounds)
        (unless (sb-alien:null-alien r1) (setf (sb-alien:deref r1) sr))
        (unless (sb-alien:null-alien c1) (setf (sb-alien:deref c1) sc))
        (unless (sb-alien:null-alien r2) (setf (sb-alien:deref r2) er))
        (unless (sb-alien:null-alien c2) (setf (sb-alien:deref c2) ec))
        1)))

(sb-alien:define-alien-callable host-get-doc-filename (* sb-alien:char) ()
  (let* ((fn (or *current-filename* ""))
         (len (min (length fn) 511)))
    (loop for i from 0 below len do
      (setf (sb-alien:deref *host-filename-buf* i)
            (char-code (char fn i))))
    (setf (sb-alien:deref *host-filename-buf* len) 0)
    *host-filename-buf*))

(sb-alien:define-alien-callable host-save-file-dialog sb-alien:int
    ((dest (* sb-alien:char))
     (max-len sb-alien:size-t))
  (if (or (sb-alien:null-alien dest) (<= max-len 0))
      0
      (let* ((prefill
               (let ((s (make-string 0)))
                 (loop for i from 0 below max-len
                       for code = (sb-alien:deref dest i)
                       until (zerop code)
                       do (setf s (concatenate 'string s
                                               (string (code-char code)))))
                 s))
             (chosen (if (> (length prefill) 0)
                         (ui-browser-save-dialog prefill)
                         (ui-browser-save-dialog))))
        (if (or (null chosen) (zerop (length chosen)))
            (progn
              (setf (sb-alien:deref dest 0) 0)
              0)
            (let ((len (min (length chosen) (1- max-len))))
              (loop for i from 0 below len do
                (setf (sb-alien:deref dest i) (char-code (char chosen i))))
              (setf (sb-alien:deref dest len) 0)
              1)))))

(defun init-host-api ()
  (unless *host-api-alien*
    (setf *host-api-alien* (sb-alien:make-alien se-host-api)
          *host-active-line-buf* (sb-alien:make-alien sb-alien:char 1024)
          *host-active-line-len* (sb-alien:make-alien (sb-alien:unsigned 16))
          *host-cur-doc-row* (sb-alien:make-alien (sb-alien:unsigned 16))
          *host-cur-col* (sb-alien:make-alien (sb-alien:unsigned 16))
          *host-doc-modified* (sb-alien:make-alien (sb-alien:unsigned 8))
          *host-filename-buf* (sb-alien:make-alien sb-alien:char 512)))
  (setf (sb-alien:slot *host-api-alien* 'struct-size) 240
        (sb-alien:slot *host-api-alien* 'abi-version) +se-plugin-abi-version+
        (sb-alien:slot *host-api-alien* 'reserved) 0
        (sb-alien:slot *host-api-alien* 'fetch-line)
        (sb-alien:alien-sap (sb-alien:alien-callable-function 'host-fetch-line))
        (sb-alien:slot *host-api-alien* 'store-line)
        (sb-alien:alien-sap (sb-alien:alien-callable-function 'host-store-line))
        (sb-alien:slot *host-api-alien* 'insert-line)
        (sb-alien:alien-sap (sb-alien:alien-callable-function
                             'host-insert-line))
        (sb-alien:slot *host-api-alien* 'delete-line)
        (sb-alien:alien-sap (sb-alien:alien-callable-function
                             'host-delete-line))
        (sb-alien:slot *host-api-alien* 'clear-document)
        (sb-alien:alien-sap (sb-alien:alien-callable-function
                             'host-clear-document))
        (sb-alien:slot *host-api-alien* 'get-total-lines)
        (sb-alien:alien-sap (sb-alien:alien-callable-function
                             'host-get-total-lines))
        (sb-alien:slot *host-api-alien* 'active-line-buf)
        *host-active-line-buf*
        (sb-alien:slot *host-api-alien* 'active-line-len)
        *host-active-line-len*
        (sb-alien:slot *host-api-alien* 'cur-doc-row)
        *host-cur-doc-row*
        (sb-alien:slot *host-api-alien* 'cur-col)
        *host-cur-col*
        (sb-alien:slot *host-api-alien* 'doc-modified)
        *host-doc-modified*
        (sb-alien:slot *host-api-alien* 'get-cursor)
        (sb-alien:alien-sap (sb-alien:alien-callable-function 'host-get-cursor))
        (sb-alien:slot *host-api-alien* 'set-cursor)
        (sb-alien:alien-sap (sb-alien:alien-callable-function 'host-set-cursor))
        (sb-alien:slot *host-api-alien* 'get-geometry)
        (sb-alien:alien-sap (sb-alien:alien-callable-function
                             'host-get-geometry))
        (sb-alien:slot *host-api-alien* 'putc)
        (sb-alien:alien-sap (sb-alien:alien-callable-function 'host-putc))
        (sb-alien:slot *host-api-alien* 'print-str)
        (sb-alien:alien-sap (sb-alien:alien-callable-function 'host-print-str))
        (sb-alien:slot *host-api-alien* 'get-key)
        (sb-alien:alien-sap (sb-alien:alien-callable-function 'host-get-key))
        (sb-alien:slot *host-api-alien* 'check-key)
        (sb-alien:alien-sap (sb-alien:alien-callable-function 'host-check-key))
        (sb-alien:slot *host-api-alien* 'locate)
        (sb-alien:alien-sap (sb-alien:alien-callable-function 'host-locate))
        (sb-alien:slot *host-api-alien* 'hide-cursor)
        (sb-alien:alien-sap (sb-alien:alien-callable-function
                             'host-hide-cursor))
        (sb-alien:slot *host-api-alien* 'show-cursor)
        (sb-alien:alien-sap (sb-alien:alien-callable-function
                             'host-show-cursor))
        (sb-alien:slot *host-api-alien* 'set-status-msg)
        (sb-alien:alien-sap (sb-alien:alien-callable-function
                             'host-set-status-msg))
        (sb-alien:slot *host-api-alien* 'redraw-screen)
        (sb-alien:alien-sap (sb-alien:alien-callable-function
                             'host-redraw-screen))
        (sb-alien:slot *host-api-alien* 'render-status-bar)
        (sb-alien:alien-sap (sb-alien:alien-callable-function
                             'host-render-status-bar))
        (sb-alien:slot *host-api-alien* 'modal-alert)
        (sb-alien:alien-sap (sb-alien:alien-callable-function
                             'host-modal-alert))
        (sb-alien:slot *host-api-alien* 'modal-confirm)
        (sb-alien:alien-sap (sb-alien:alien-callable-function
                             'host-modal-confirm))
        (sb-alien:slot *host-api-alien* 'get-block-bounds)
        (sb-alien:alien-sap (sb-alien:alien-callable-function
                             'host-get-block-bounds))
        (sb-alien:slot *host-api-alien* 'get-doc-filename)
        (sb-alien:alien-sap (sb-alien:alien-callable-function
                             'host-get-doc-filename))
        (sb-alien:slot *host-api-alien* 'save-file-dialog)
        (sb-alien:alien-sap (sb-alien:alien-callable-function
                             'host-save-file-dialog))))

;;; Builtin Plugins

(defun run-beautify-buffer ()
  (beautify-assembly-buffer)
  +se-plugin-doc-mod+)

;;; Plugin Registry and Slot Management

(defstruct plugin-slot
  (active nil :type boolean)
  (is-builtin nil :type boolean)
  (so-handle nil)
  (so-path "" :type string)
  (name "--------" :type string)
  (version "--" :type string)
  (description "" :type string)
  (capabilities 0 :type (unsigned-byte 16))
  (file-size 0 :type integer)
  (desc-alien nil)
  (builtin-exec nil))

(defparameter *plugin-slots*
  (make-array +plugin-max-slots+ :element-type 'plugin-slot))

(defparameter *plugin-search-path* "plugins:./plugins:.")
(defparameter *plugin-auto-probe* nil)

(declaim (ftype (function (t) t) plugin-unload-slot))
(declaim (ftype (function (t t) t) plugin-load-so-into-slot))

(defun plugin-init-registry ()
  (init-host-api)
  (loop for i from 0 below +plugin-max-slots+ do
    (setf (aref *plugin-slots* i) (make-plugin-slot)))

  (setf (aref *plugin-slots* 0)
        (make-plugin-slot :active nil
                          :is-builtin nil
                          :name ""
                          :description ""
                          :capabilities 0
                          :builtin-exec nil))

  (setf (aref *plugin-slots* 1)
        (make-plugin-slot :active nil
                          :is-builtin nil
                          :name ""
                          :description ""
                          :capabilities 0
                          :builtin-exec nil))

  (setf (aref *plugin-slots* 2)
        (make-plugin-slot :active nil
                          :is-builtin nil
                          :name ""
                          :description ""
                          :capabilities 0
                          :builtin-exec nil)))

(defun plugin-load-so-into-slot (slot-idx so-path)
  (when (or (< slot-idx 0) (>= slot-idx +plugin-max-slots+)
            (null so-path) (zerop (length so-path)))
    (return-from plugin-load-so-into-slot nil))
  (unless (probe-file so-path)
    (return-from plugin-load-so-into-slot nil))
  (handler-case
      (let* ((rtld-now 2)
             (rtld-local 0)
             (flags (logior rtld-now rtld-local))
             (handle (c-dlopen so-path flags)))
        (when (sb-alien:null-alien handle)
          (return-from plugin-load-so-into-slot nil))
        (let ((sym (c-dlsym handle "se_plugin_get_descriptor")))
          (when (sb-alien:null-alien sym)
            (c-dlclose handle)
            (return-from plugin-load-so-into-slot nil))
          (let* ((fn-typed (sb-alien:cast sym
                             (* (sb-alien:function (* se-plugin-desc)))))
                 (desc (sb-alien:alien-funcall fn-typed)))
            (when (or (sb-alien:null-alien desc)
                      (/= (sb-alien:slot desc 'magic) +se-plugin-magic+)
                      (/= (sb-alien:slot desc 'abi-version)
                          +se-plugin-abi-version+))
              (c-dlclose handle)
              (return-from plugin-load-so-into-slot nil))
            (let ((name (make-string 16 :initial-element #\Space))
                  (desc-str (make-string 48 :initial-element #\Space)))
              (loop for i from 0 below 16 do
                (let ((code (sb-alien:deref (sb-alien:slot desc 'name) i)))
                  (if (zerop code)
                      (return)
                      (setf (char name i) (code-char (logand code #xFF))))))
              (loop for i from 0 below 48 do
                (let ((code (sb-alien:deref
                             (sb-alien:slot desc 'description) i)))
                  (if (zerop code)
                      (return)
                      (setf (char desc-str i)
                            (code-char (logand code #xFF))))))
              (plugin-unload-slot slot-idx)
              (ignore-errors (sb-alien:load-shared-object so-path))
              (let ((ver-str "--")
                    (vsym (c-dlsym handle "se_plugin_get_version"))
                    (fsize (or (ignore-errors
                                 (with-open-file (s so-path :element-type
                                                    '(unsigned-byte 8))
                                   (file-length s)))
                               0)))
                (unless (sb-alien:null-alien vsym)
                  (let* ((vfn (sb-alien:cast vsym
                                (* (sb-alien:function sb-alien:c-string))))
                         (v (ignore-errors (sb-alien:alien-funcall vfn))))
                    (when (and (stringp v) (> (length v) 0))
                      (setf ver-str v))))
                (setf (aref *plugin-slots* slot-idx)
                      (make-plugin-slot
                       :active t
                       :is-builtin nil
                       :so-handle handle
                       :so-path so-path
                       :name (string-trim " " name)
                       :version ver-str
                       :description (string-trim " " desc-str)
                       :capabilities (sb-alien:slot desc 'capabilities)
                       :file-size fsize
                       :desc-alien desc)))
              t))))
    (error () nil)))

(defun plugin-unload-slot (slot-idx)
  (when (and (>= slot-idx 0) (< slot-idx +plugin-max-slots+))
    (let ((slot (aref *plugin-slots* slot-idx)))
      (when (plugin-slot-active slot)
        (when (and (not (plugin-slot-is-builtin slot))
                   (plugin-slot-so-handle slot))
          (c-dlclose (plugin-slot-so-handle slot))
          (ignore-errors
            (sb-alien:unload-shared-object (plugin-slot-so-path slot))))
        (setf (aref *plugin-slots* slot-idx) (make-plugin-slot))))))

(defun plugin-cleanup ()
  (loop for i from 0 below +plugin-max-slots+ do
    (plugin-unload-slot i)))

(defun resolve-so-path (name)
  (when (and name (> (length name) 0))
    (if (find #\/ name)
        (when (probe-file name) name)
        (let* ((dot-pos (position #\. name :from-end t))
               (base (string-downcase
                      (if dot-pos (subseq name 0 dot-pos) name)))
               (dirs (loop for start = 0 then (1+ colon)
                           for colon = (position #\: *plugin-search-path*
                                                 :start start)
                           collect (string-trim '(#\Space #\Tab)
                                                (subseq *plugin-search-path*
                                                        start colon))
                           while colon)))
          (dolist (dir dirs nil)
            (when (> (length dir) 0)
              (when (and (>= (length name) 3)
                         (string-equal (subseq name (- (length name) 3))
                                       ".so"))
                (let ((p (format nil "~A/~A" dir name)))
                  (when (probe-file p) (return-from resolve-so-path p))))
              (let ((p (format nil "~A/~A.so" dir base)))
                (when (probe-file p) (return-from resolve-so-path p)))))))))

(defun save-plugin-cfg ()
  (let ((cfg-path (if (probe-file "plugins")
                      "plugins/PLUGIN.CFG"
                      "PLUGIN.CFG")))
    (with-open-file (out cfg-path :direction :output
                                  :if-exists :supersede
                                  :if-does-not-exist :create)
      (format out "# Linux Screen Editor (SE) Plugin Configuration~%")
      (format out "SEARCH_PATH=~A~%" *plugin-search-path*)
      (format out "AUTO_PROBE=~A~%~%" (if *plugin-auto-probe* "1" "0"))
      (loop for i from 0 below +plugin-max-slots+ do
        (let ((slot (aref *plugin-slots* i)))
          (if (and (plugin-slot-active slot)
                   (plugin-slot-so-path slot)
                   (> (length (plugin-slot-so-path slot)) 0))
              (let* ((p (plugin-slot-so-path slot))
                     (slash (position #\/ p :from-end t))
                     (fname (if slash (subseq p (1+ slash)) p)))
                (format out "SLOT~D=~A~%" i fname))
              (format out "SLOT~D=~%" i)))))
    t))

(defun plugin-autoload-mgr ()
  (let ((cfg-paths (list "plugins/PLUGIN.CFG" "PLUGIN.CFG"))
        (found-cfg nil))
    (dolist (cfg-path cfg-paths)
      (when (probe-file cfg-path)
        (with-open-file (in cfg-path :direction :input
                                     :if-does-not-exist nil)
          (when in
            (setf found-cfg t)
            (loop for raw-line = (read-line in nil nil)
                  while raw-line do
              (let ((line (string-trim '(#\Space #\Tab #\Return #\Newline)
                                       raw-line)))
                (unless (or (= (length line) 0)
                            (char= (char line 0) #\#)
                            (char= (char line 0) #\;))
                  (cond
                    ((and (>= (length line) 12)
                          (string-equal (subseq line 0 12) "SEARCH_PATH="))
                     (let ((val (string-trim '(#\Space #\Tab)
                                             (subseq line 12))))
                       (if (or (string= val "default") (= (length val) 0))
                           (setf *plugin-search-path* "plugins:./plugins:.")
                           (setf *plugin-search-path* val))))
                    ((and (>= (length line) 11)
                          (string-equal (subseq line 0 11) "AUTO_PROBE="))
                     (let ((val (string-trim '(#\Space #\Tab)
                                             (subseq line 11))))
                       (setf *plugin-auto-probe*
                             (or (string= val "1")
                                 (string-equal val "y")))))
                    ((and (>= (length line) 6)
                          (string-equal (subseq line 0 4) "SLOT")
                          (position #\= line :start 4))
                     (let* ((eq-pos (position #\= line :start 4))
                            (slot-str (subseq line 4 eq-pos))
                            (slot-idx (ignore-errors
                                       (parse-integer slot-str)))
                            (raw-val (subseq line (1+ eq-pos)))
                            (comma-pos (position #\, raw-val))
                            (cut-val (if comma-pos
                                         (subseq raw-val 0 comma-pos)
                                         raw-val))
                            (target (string-trim '(#\Space #\Tab) cut-val)))
                       (when (and slot-idx
                                  (>= slot-idx 0)
                                  (< slot-idx +plugin-max-slots+)
                                  (> (length target) 0))
                         (let ((resolved (resolve-so-path target)))
                           (when resolved
                             (plugin-load-so-into-slot slot-idx
                                                       resolved))))))))))))
        (return)))
    (unless found-cfg
      (return-from plugin-autoload-mgr nil))
    (when *plugin-auto-probe*
      (let ((slot0 (aref *plugin-slots* 0)))
        (unless (plugin-slot-active slot0)
          (let ((p (resolve-so-path "wordcnt.so")))
            (when p (plugin-load-so-into-slot 0 p)))))
      (let ((slot1 (aref *plugin-slots* 1)))
        (unless (plugin-slot-active slot1)
          (let ((p (resolve-so-path "rot13.so")))
            (when p (plugin-load-so-into-slot 1 p)))))
      (let ((slot2 (aref *plugin-slots* 2)))
        (unless (plugin-slot-active slot2)
          (let ((p (resolve-so-path "beautify.so")))
            (when p (plugin-load-so-into-slot 2 p)))))
      (let ((slot3 (aref *plugin-slots* 3)))
        (unless (plugin-slot-active slot3)
          (let ((p (resolve-so-path "markdown.so")))
            (when p (plugin-load-so-into-slot 3 p))))))))

(defun plugin-exec-slot (slot-idx action)
  (when (or (< slot-idx 0) (>= slot-idx +plugin-max-slots+))
    (return-from plugin-exec-slot -1))
  (let ((slot (aref *plugin-slots* slot-idx)))
    (unless (plugin-slot-active slot)
      (return-from plugin-exec-slot -1))
    (if (plugin-slot-is-builtin slot)
        (cond
          ((= action 0)
           (if (plugin-slot-builtin-exec slot)
               (funcall (plugin-slot-builtin-exec slot))
               0))
          ((= action 1)
           (modal-alert (format nil "About ~A" (plugin-slot-name slot))
                        (plugin-slot-description slot)
                        "Builtin Native Subsystem Plugin")
           0)
          ((= action 2)
           (modal-alert "Configuration"
                        "This plugin has no configurable settings."
                        "Default parameters are active.")
           0)
          (t 0))
        (let ((desc (plugin-slot-desc-alien slot)))
          (unless desc
            (return-from plugin-exec-slot -1))
          (pack-line *cur-row*)
          (unpack-line *cur-row*)
          (let ((len (min (length *active-line-buf*) 1023)))
            (loop for i from 0 below len do
              (setf (sb-alien:deref *host-active-line-buf* i)
                    (char-code (char *active-line-buf* i))))
            (setf (sb-alien:deref *host-active-line-buf* len) 0
                  (sb-alien:deref *host-active-line-len*) len
                  (sb-alien:deref *host-cur-doc-row*) *cur-row*
                  (sb-alien:deref *host-cur-col*) *cur-col*
                  (sb-alien:deref *host-doc-modified*) *file-modified*))
          (let* ((fn (or *current-filename* ""))
                 (flen (min (length fn) 511)))
            (loop for i from 0 below flen do
              (setf (sb-alien:deref *host-filename-buf* i)
                    (char-code (char fn i))))
            (setf (sb-alien:deref *host-filename-buf* flen) 0))

          (let ((res 0))
            (cond
              ((= action 0)
               (let ((fn-exec (sb-alien:slot desc 'execute)))
                 (unless (sb-alien:null-alien fn-exec)
                   (setf res (sb-alien:alien-funcall fn-exec
                               *host-api-alien* nil)))))
              ((= action 1)
               (let ((fn-about (sb-alien:slot desc 'about)))
                 (if (sb-alien:null-alien fn-about)
                     (modal-alert (format nil "About ~A"
                                          (plugin-slot-name slot))
                                  (plugin-slot-description slot)
                                  "Native Linux Dynamic Shared Object")
                     (setf res (sb-alien:alien-funcall fn-about
                                 *host-api-alien* nil)))))
              ((= action 2)
               (let ((fn-config (sb-alien:slot desc 'config)))
                 (if (sb-alien:null-alien fn-config)
                     (modal-alert "Configuration"
                                  "This plugin has no configurable settings."
                                  "Default parameters are active.")
                     (setf res (sb-alien:alien-funcall fn-config
                                 *host-api-alien* nil))))))

            (cond
              ((= res +se-plugin-line-mod+)
               (let ((mod-len (sb-alien:deref *host-active-line-len*)))
                 (setf (fill-pointer *active-line-buf*) 0)
                 (loop for i from 0 below mod-len do
                   (vector-push-extend
                    (code-char (logand (sb-alien:deref
                                        *host-active-line-buf* i) #xFF))
                    *active-line-buf*))
                 (setf *active-line-dirty* t
                       *file-modified* 1)
                 (pack-line *cur-row*)
                 (render-line *cur-row*)
                 (render-status-bar)))
              ((= res +se-plugin-doc-mod+)
               (setf *file-modified* 1)
               (pack-line *cur-row*)
               (unpack-line *cur-row*)
               (clear-screen)
               (render-all-lines))
              ((/= (sb-alien:deref *host-doc-modified*) 0)
               (setf *file-modified* 1)))

            (when (or (= res 17) (= res +key-ctrl-q+))
              (when (/= (modal-confirm-save-changes) +modal-res-cancel+)
                (setf *exit-flag* 1)))
            res)))))

;;; Context Plugin Palette (Ctrl+P)

(defun show-plugin-palette-ctx (ctx)
  (let ((active-indices nil))
    (loop for i from 0 below +plugin-max-slots+ do
      (let ((slot (aref *plugin-slots* i)))
        (when (plugin-slot-active slot)
          (push i active-indices))))
    (setf active-indices (nreverse active-indices))
    (when (null active-indices)
      (modal-alert "Plugin Palette"
                   "No plugins are currently loaded."
                   "Use Ctrl+Z to load dynamic plugins.")
      (return-from show-plugin-palette-ctx nil))

    (multiple-value-bind (active-rows active-cols) (get-active-dims)
      (let* ((width 50)
             (num-items (length active-indices))
             (max-vis (if (>= active-rows 32) +plugin-max-slots+ 8))
             (vis-rows (min num-items max-vis))
             (height (+ vis-rows 6))
             (top (if (> active-rows height)
                      (1+ (floor (- active-rows height) 2))
                      1))
             (left (if (> active-cols width)
                       (1+ (floor (- active-cols width) 2))
                       1))
             (title (case ctx
                      (#.+plug-ctx-editor+
                       "        Plugins for Editor (Run Plugin)         ")
                      (#.+plug-ctx-splash+
                       "          All Available Installed Plugins       ")
                      (#.+plug-ctx-config+
                       "       Plugins with Configurable Settings       ")
                      (#.+plug-ctx-mem-info+
                       "        Plugins with Far RAM Memory Usage       ")
                      (#.+plug-ctx-plugin-mgr+
                       "            Installed Plugin Catalog            ")
                      (#.+plug-ctx-help+
                       "       Plugins with Embedded Documentation      ")
                      (otherwise
                       "        Plugins for Editor (Run Plugin)         ")))
             (selected 0)
             (scroll-top 0))
        (hal-console-set-cursor-vis 0)
        (loop
          (cond
            ((< selected scroll-top) (setf scroll-top selected))
            ((>= selected (+ scroll-top vis-rows))
             (setf scroll-top (1+ (- selected vis-rows)))))
          (modal-draw-frame top left width height title)
          (loop for row from 0 below vis-rows do
            (let* ((idx (+ scroll-top row))
                   (slot-idx (nth idx active-indices))
                   (slot (aref *plugin-slots* slot-idx))
                   (marker (if (= idx selected) #\> #\Space))
                   (name (plugin-slot-name slot))
                   (desc (plugin-slot-description slot))
                   (n12 (if (> (length name) 12) (subseq name 0 12) name))
                   (d30 (if (> (length desc) 30) (subseq desc 0 30) desc))
                   (line-str (format nil "~C[~2,'0D] ~12A~30A"
                                     marker slot-idx n12 d30)))
              (modal-draw-row-left (+ top 3 row) left width line-str)))
          (modal-draw-horiz-border (+ top 3 vis-rows) left width)
          (modal-draw-row-centered
           (+ top 4 vis-rows) left width
           " [Up]   [Down]=Select  [Enter]=Exec  [ESC]=Exit ")
          (hal-console-flush)
          (let ((k (hal-keyboard-wait-key)))
            (cond
              ((or (= k +key-esc+) (= k +key-ctrl-p+)
                   (= k (char-code #\q)) (= k (char-code #\Q)))
               (when (zerop (get-is-splash-screen))
                 (hal-console-set-cursor-vis 1)
                 (clear-screen)
                 (render-all-lines))
               (return))
              ((= k +key-up+)
               (setf selected (if (> selected 0)
                                  (1- selected)
                                  (1- num-items))))
              ((or (= k +key-down+) (= k +key-tab+))
               (setf selected (mod (1+ selected) num-items)))
              ((and (>= k (char-code #\0)) (<= k (char-code #\9)))
               (let* ((target (- k (char-code #\0)))
                      (pos (position target active-indices)))
                 (when pos
                   (loop while (/= (hal-keyboard-check-key) 0) do
                     (let ((dk (hal-keyboard-get-key)))
                       (when (and (/= dk 13) (/= dk 10) (/= dk +key-enter+)
                                  (> dk 0))
                         (return))))
                   (when (zerop (get-is-splash-screen))
                     (hal-console-set-cursor-vis 1))
                   (let ((res (plugin-exec-slot target 0)))
                     (when (or (= res +key-ctrl-q+) (= res 17))
                       (when (/= (modal-confirm-save-changes)
                                 +modal-res-cancel+)
                         (setf *exit-flag* 1)
                         (return)))
                     (hal-console-clear)
                     (when (zerop (get-is-splash-screen))
                       (hal-console-set-cursor-vis 1)
                       (render-all-lines)))
                   (return))))
              ((or (= k +key-enter+) (= k 10) (= k 13))
               (let ((slot-to-exec (nth selected active-indices)))
                 (loop while (/= (hal-keyboard-check-key) 0) do
                   (let ((dk (hal-keyboard-get-key)))
                     (when (and (/= dk 13) (/= dk 10) (/= dk +key-enter+)
                                (> dk 0))
                       (return))))
                 (when (zerop (get-is-splash-screen))
                   (hal-console-set-cursor-vis 1))
                 (let ((res (plugin-exec-slot slot-to-exec 0)))
                   (when (or (= res +key-ctrl-q+) (= res 17))
                     (when (/= (modal-confirm-save-changes)
                               +modal-res-cancel+)
                       (setf *exit-flag* 1)
                       (return)))
                   (hal-console-clear)
                   (when (zerop (get-is-splash-screen))
                     (hal-console-set-cursor-vis 1)
                     (render-all-lines)))
                 (return))))))))))

(defun show-plugin-palette ()
  (let ((ctx (if (/= (get-is-splash-screen) 0)
                 +plug-ctx-splash+
                 +plug-ctx-editor+)))
    (show-plugin-palette-ctx ctx)))

;;; Interactive Plugin Manager UI (Ctrl+Z)

(defun plugin-manager-ui ()
  (let ((prev-splash (get-is-splash-screen))
        (selected 0)
        (scroll-top 0))
    (set-is-splash-screen 1)
    (hal-console-set-cursor-vis 0)
    (loop
      (multiple-value-bind (active-rows active-cols) (get-active-dims)
        (declare (ignore active-cols))
        (let* ((vis-rows (if (>= active-rows 32) +plugin-max-slots+ 8))
               (active-count (count-if #'plugin-slot-active *plugin-slots*))
               (sp-disp (if (> (length *plugin-search-path*) 32)
                            (subseq *plugin-search-path* 0 32)
                            *plugin-search-path*))
               (lines (make-list (+ 8 vis-rows) :initial-element "")))
          (cond
            ((>= vis-rows +plugin-max-slots+) (setf scroll-top 0))
            ((< selected scroll-top) (setf scroll-top selected))
            ((>= selected (+ scroll-top vis-rows))
             (setf scroll-top (1+ (- selected vis-rows)))))
          (setf (nth 0 lines)
                (concatenate 'string
                             "              SE - Plugin Manager "
                             "(64-Bit Dynamic Shared Objects)"))
          (setf (nth 1 lines) "")
          (setf (nth 2 lines)
                (format nil "   Search: [~32A]               Loaded: [~D/16]"
                        sp-disp active-count))
          (setf (nth 3 lines) "")
          (setf (nth 4 lines)
                (concatenate 'string
                             "  Slot  Plugin Name  Ver    Type Size    "
                             "Exec Mode  Capabilities  Status  "))
          (setf (nth 5 lines)
                (concatenate 'string
                             "  -----+------------+------+----+-------+"
                             "----------+-------------+--------"))
          (loop for row from 0 below vis-rows do
            (let* ((i (+ scroll-top row))
                   (slot (aref *plugin-slots* i))
                   (marker (if (= i selected) #\> #\Space)))
              (if (plugin-slot-active slot)
                  (let* ((name-str (plugin-slot-name slot))
                         (raw-ver (plugin-slot-version slot))
                         (ver-str (if (and raw-ver (> (length raw-ver) 0))
                                      raw-ver "--"))
                         (type-str (if (plugin-slot-is-builtin slot)
                                       "BLTN" "SO"))
                         (mode-str (if (plugin-slot-is-builtin slot)
                                       "BUILTIN" "SHARED LIB"))
                         (fsize (plugin-slot-file-size slot))
                         (size-str (if (> fsize 0)
                                       (format nil "~DB" fsize)
                                       "--"))
                         (caps (plugin-slot-capabilities slot))
                         (cap-str (cond
                                    ((and (/= (logand caps 4) 0)
                                          (/= (logand caps 8) 0))
                                     "Doc, Modal")
                                    ((/= (logand caps 4) 0) "Doc Mutate")
                                    ((/= (logand caps 8) 0) "Modal UI")
                                    ((/= (logand caps 1) 0) "Filter")
                                    ((/= (logand caps 2) 0) "Read Only")
                                    (t "Standard"))))
                    (setf (nth (+ 6 row) lines)
                          (format nil
                                  (concatenate
                                   'string
                                   "  ~C[~2,'0D] ~12A ~6A ~4A ~7A "
                                   "~10A ~13A [Ready] ")
                                  marker i name-str ver-str type-str size-str
                                  mode-str cap-str)))
                  (setf (nth (+ 6 row) lines)
                        (format nil
                                (concatenate
                                 'string
                                 "  ~C[~2,'0D] ~12A ~6A ~4A ~7A "
                                 "~10A ~13A [Free]  ")
                                marker i "(empty slot)" "--" "--" "--" "--"
                                "--")))))
          (setf (nth (+ 6 vis-rows) lines) "")
          (setf (nth (+ 7 vis-rows) lines)
                (concatenate 'string
                             " [Up/Dn]=Sel   [L]=Load   [U]=Unload   [P]=Path  "
                             " [S]=Save Config   [Q]=Exit"))
          (render-centered-text-block lines 75)
          (hal-console-flush)
          (let ((k (hal-keyboard-wait-key)))
            (cond
              ((or (= k +key-esc+)
                   (= k (char-code #\q))
                   (= k (char-code #\Q)))
               (return))
              ((= k +key-up+)
               (setf selected (if (> selected 0)
                                  (1- selected)
                                  (1- +plugin-max-slots+))))
              ((or (= k +key-down+) (= k +key-tab+))
               (setf selected (mod (1+ selected) +plugin-max-slots+)))
              ((and (>= k (char-code #\0)) (<= k (char-code #\9)))
               (setf selected (- k (char-code #\0))))
              ((or (= k (char-code #\p)) (= k (char-code #\P)))
               (let ((sp (modal-prompt-text "Plugin Search Path"
                                            "Path (colon-separated):"
                                            *plugin-search-path* 128)))
                 (when (and sp (> (length (string-trim " " sp)) 0))
                   (setf *plugin-search-path* (string-trim " " sp)))))
              ((or (= k (char-code #\s)) (= k (char-code #\S)))
               (if (save-plugin-cfg)
                   (modal-alert "Save Plugin Configuration"
                                "[Saved to PLUGIN.CFG]"
                                "Press any key to continue")
                   (modal-alert "Save Failed"
                                "Could not write to PLUGIN.CFG"
                                "Press any key to continue")))
              ((or (= k (char-code #\u)) (= k (char-code #\U)))
               (plugin-unload-slot selected))
              ((or (= k (char-code #\l)) (= k (char-code #\L)))
               (let ((path (ui-browser-load-plugin-dialog)))
                 (when (and path (> (length (string-trim " " path)) 0))
                   (let* ((trimmed (string-trim " " path))
                          (resolved (or (resolve-so-path trimmed) trimmed)))
                     (unless (plugin-load-so-into-slot selected resolved)
                       (modal-alert "Load Failed"
                                    "Could not load shared object."
                                    (or (c-dlerror) "Unknown error")))))))
              ((or (= k (char-code #\a)) (= k (char-code #\A)))
               (let ((slot (aref *plugin-slots* selected)))
                 (when (plugin-slot-active slot)
                   (plugin-exec-slot selected 1))))
              ((or (= k +key-enter+) (= k 10) (= k 13))
               (let ((slot (aref *plugin-slots* selected)))
                 (if (plugin-slot-active slot)
                     (progn
                       (plugin-exec-slot selected 0)
                       (return))
                     (let ((path (ui-browser-load-plugin-dialog)))
                       (when (and path (> (length (string-trim " " path)) 0))
                         (let* ((trimmed (string-trim " " path))
                                (resolved (or (resolve-so-path trimmed)
                                              trimmed)))
                           (unless (plugin-load-so-into-slot selected resolved)
                             (modal-alert
                              "Load Failed"
                              "Could not load shared object."
                              (or (c-dlerror)
                                  "Unknown error"))))))))))))))
    (set-is-splash-screen prev-splash)
    (clear-screen)
    (when (zerop prev-splash)
      (hal-console-set-cursor-vis 1)
      (render-all-lines))))
