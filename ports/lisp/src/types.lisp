;;; types.lisp - Constants and enumerated types for SE Common Lisp profile
(in-package :se-lisp)

;;; Key code constants
(defconstant +key-ctrl-a+ 1)
(defconstant +key-ctrl-b+ 2)
(defconstant +key-ctrl-c+ 3)
(defconstant +key-ctrl-d+ 4)
(defconstant +key-ctrl-e+ 5)
(defconstant +key-ctrl-f+ 6)
(defconstant +key-ctrl-g+ 7)
(defconstant +key-bs+     8)
(defconstant +key-tab+    9)
(defconstant +key-ctrl-k+ 11)
(defconstant +key-ctrl-l+ 12)
(defconstant +key-enter+  13)
(defconstant +key-ctrl-n+ 14)
(defconstant +key-ctrl-o+ 15)
(defconstant +key-ctrl-p+ 16)
(defconstant +key-ctrl-q+ 17)
(defconstant +key-ctrl-r+ 18)
(defconstant +key-ctrl-s+ 19)
(defconstant +key-ctrl-t+ 20)
(defconstant +key-ctrl-u+ 21)
(defconstant +key-ctrl-v+ 22)
(defconstant +key-ctrl-w+ 23)
(defconstant +key-ctrl-x+ 24)
(defconstant +key-ctrl-y+ 25)
(defconstant +key-ctrl-z+ 26)
(defconstant +key-esc+    27)
(defconstant +key-bs-alt+ 127)

(defconstant +key-up+     128)
(defconstant +key-down+   129)
(defconstant +key-left+   130)
(defconstant +key-right+  131)
(defconstant +key-home+   132)
(defconstant +key-end+    133)
(defconstant +key-pgup+   134)
(defconstant +key-pgdn+   135)
(defconstant +key-ins+    136)
(defconstant +key-del+    137)
(defconstant +key-shift-up+    138)
(defconstant +key-shift-down+  139)
(defconstant +key-shift-left+  140)
(defconstant +key-shift-right+ 141)

;;; Visual text attributes
(defconstant +attr-normal+  0)
(defconstant +attr-inverse+ 1)
(defconstant +attr-dim+     2)
(defconstant +attr-bold+    3)

;;; Screen geometry modes
(defconstant +mode-80x24+   0)
(defconstant +mode-120x40+  1)
(defconstant +mode-native+  2)

;;; Block selection modes
(defconstant +block-mode-off+        0)
(defconstant +block-mode-selecting+  1)
(defconstant +block-mode-solidified+ 2)

;;; File format / line endings
(defconstant +fmt-linux+ 0)
(defconstant +fmt-cpm+   1)

;;; Modal dialog return codes
(defconstant +modal-res-yes+    1)
(defconstant +modal-res-no+     2)
(defconstant +modal-res-cancel+ 3)

;;; Maximum buffer dimensions
(defconstant +max-line-chars+    1024)
(defconstant +max-filename-len+  256)
(defconstant +modal-box-width+   50)
(defconstant +max-browser-files+ 512)

;;; Plugin ABI constants conforming to se_plugin_abi.h
(defconstant +se-plugin-magic+       #x4C504553)
(defconstant +se-plugin-abi-version+ #x0117)
(defconstant +se-cap-doc-mutate+     #x0004)
(defconstant +se-cap-modal-ui+       #x0008)
(defconstant +se-cap-has-about+      #x0010)
(defconstant +se-cap-has-config+     #x0020)
(defconstant +se-cap-has-vfs+        #x0100)
(defconstant +se-plugin-ok+          0)
(defconstant +se-plugin-line-mod+    1)
(defconstant +se-plugin-doc-mod+     2)
(defconstant +se-plugin-err+         -1)
(defconstant +plugin-max-slots+      16)

;;; Plugin palette context constants
(defconstant +plug-ctx-editor+     0)
(defconstant +plug-ctx-splash+     1)
(defconstant +plug-ctx-config+     2)
(defconstant +plug-ctx-mem-info+   3)
(defconstant +plug-ctx-plugin-mgr+ 4)
(defconstant +plug-ctx-help+       5)

(defparameter *exit-flag* 0)
(defparameter *max-lines* 16384)
(defparameter *browser-target-line* 0)
