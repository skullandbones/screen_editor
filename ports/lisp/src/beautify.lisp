;;; beautify.lisp - Built-in Z80 assembly code beautifier engine
(in-package :se-lisp)

(defparameter *z80-mnemonics*
  '("LD" "ADD" "ADC" "SUB" "SBC" "AND" "OR" "XOR" "CP" "INC"
    "DEC" "JP" "JR" "CALL" "RET" "RETI" "RETN" "RST" "DJNZ" "PUSH"
    "POP" "EX" "EXX" "LDI" "LDIR" "LDD" "LDDR" "CPI" "CPIR" "CPD"
    "CPDR" "INI" "INIR" "IND" "INDR" "OUTI" "OTIR" "OUTD" "OTDR" "IN"
    "OUT" "RLCA" "RLA" "RRCA" "RRA" "RLC" "RL" "RRC" "RR" "SLA"
    "SRA" "SRL" "BIT" "SET" "RES" "DAA" "CPL" "NEG" "CCF" "SCF"
    "NOP" "HALT" "DI" "EI" "IM" "DB" "DW" "DS" "EQU"
    "ORG" "INCLUDE" "ALIGN" "PUBLIC" "EXTERN"))

(defparameter *z80-mnemonic-table* (make-hash-table :test 'equal))

(defun init-z80-mnemonics ()
  (clrhash *z80-mnemonic-table*)
  (dolist (m *z80-mnemonics*)
    (setf (gethash m *z80-mnemonic-table*) t)))

(init-z80-mnemonics)

(defun is-z80-mnemonic (word)
  (gethash (string-upcase word) *z80-mnemonic-table*))

(defun beautify-z80-line (src)
  (let* ((s (string-right-trim '(#\Space #\Tab) src))
         (trimmed (string-left-trim '(#\Space #\Tab) s)))
    (when (or (zerop (length trimmed))
              (char= (char trimmed 0) #\;))
      (return-from beautify-z80-line s))
    (let ((label "")
          (rest trimmed)
          (split-idx (position-if (lambda (c) (or (char= c #\Space)
                                                  (char= c #\Tab)))
                                  trimmed)))
      (if (and split-idx (> split-idx 0))
          (let ((tok (subseq trimmed 0 split-idx))
                (after (string-left-trim '(#\Space #\Tab)
                                         (subseq trimmed split-idx))))
            (if (or (char= (char tok (1- (length tok))) #\:)
                    (not (is-z80-mnemonic tok)))
                (setf label tok
                      rest after)))
          (if (and (> (length trimmed) 0)
                   (char= (char trimmed (1- (length trimmed))) #\:))
              (return-from beautify-z80-line trimmed)))
      (let ((semicolon-idx (position #\; rest))
            (comment "")
            (instruction rest))
        (when semicolon-idx
          (setf instruction (string-right-trim '(#\Space #\Tab)
                                               (subseq rest 0 semicolon-idx))
                comment (subseq rest semicolon-idx)))
        (let* ((instr-split (position-if (lambda (c) (or (char= c #\Space)
                                                         (char= c #\Tab)))
                                         instruction))
               (op "")
               (operands ""))
          (if (and instr-split (> instr-split 0))
              (setf op (subseq instruction 0 instr-split)
                    operands (string-left-trim
                              '(#\Space #\Tab)
                              (subseq instruction instr-split)))
              (setf op instruction))
          (let ((out (make-array 0 :element-type 'character
                                   :adjustable t
                                   :fill-pointer 0)))
            (if (> (length label) 0)
                (progn
                  (loop for ch across label do (vector-push-extend ch out))
                  (vector-push-extend #\Tab out))
                (vector-push-extend #\Tab out))
            (if (> (length op) 0)
                (progn
                  (loop for ch across op do (vector-push-extend ch out))
                  (when (> (length operands) 0)
                    (vector-push-extend #\Tab out)
                    (loop for ch across operands do
                      (vector-push-extend ch out))))
                (when (> (length operands) 0)
                  (loop for ch across operands do
                    (vector-push-extend ch out))))
            (when (> (length comment) 0)
              (if (< (length out) 40)
                  (let ((pad (- 40 (length out))))
                    (dotimes (i pad)
                      (vector-push-extend #\Space out)))
                  (progn
                    (vector-push-extend #\Space out)
                    (vector-push-extend #\Space out)))
              (loop for ch across comment do (vector-push-extend ch out)))
            (copy-seq out)))))))

(defun beautify-assembly-buffer ()
  (pack-line *cur-row*)
  (let ((tot (get-total-lines)))
    (loop for r from 0 below tot do
      (let* ((orig (aref *lines* r))
             (formatted (beautify-z80-line orig)))
        (setf (aref *lines* r) formatted)))
    (setf *file-modified* 1)
    (unpack-line *cur-row*)
    (render-all-lines)
    (modal-notify-status "Beautifier Complete"
                         "Assembly lines reformatted.")))
