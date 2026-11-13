// block.go - Text block selection, direct manipulation, and Block Operations.
// Part of SE.COM / Linux Native Go Profile (se-go).
// Adheres strictly to UI_UX_DESIGN.md Section 9 and golden SE.COM.

package main

import (
	"fmt"
	"os"
	"sync"
)

const (
	blockModeOff        = 0
	blockModeSelecting  = 1
	blockModeSolidified = 2
)

type blockState struct {
	blockMode    uint8
	startRow     int
	startCol     int
	endRow       int
	endCol       int
	normStartRow int
	normStartCol int
	normEndRow   int
	normEndCol   int
	mu           sync.Mutex
}

var gBlock blockState

func getBlockMode() uint8 {
	gBlock.mu.Lock()
	defer gBlock.mu.Unlock()
	return gBlock.blockMode
}

func setBlockBounds(mode uint8, sr, sc, er, ec int) {
	gBlock.mu.Lock()
	gBlock.blockMode = mode
	gBlock.startRow = sr
	gBlock.startCol = sc
	gBlock.endRow = er
	gBlock.endCol = ec
	gBlock.mu.Unlock()
	normalizeBlockBounds()
}

func startNewBlockAtCursor() {
	cr, cc := getCurPos()
	gBlock.mu.Lock()
	gBlock.blockMode = blockModeSelecting
	gBlock.startRow = cr
	gBlock.startCol = cc
	gBlock.endRow = cr
	gBlock.endCol = cc
	gBlock.mu.Unlock()
	normalizeBlockBounds()
}

func toggleBlockMode() {
	mode := getBlockMode()
	if mode == blockModeOff {
		startNewBlockAtCursor()
	} else {
		cancelBlock()
	}
}

func cancelBlock() {
	gBlock.mu.Lock()
	gBlock.blockMode = blockModeOff
	gBlock.mu.Unlock()
	renderAllLines()
}

func solidifyBlock() {
	if getBlockMode() == blockModeSelecting {
		cr, cc := getCurPos()
		gBlock.mu.Lock()
		gBlock.endRow = cr
		gBlock.endCol = cc
		gBlock.mu.Unlock()
		normalizeBlockBounds()
		gBlock.mu.Lock()
		gBlock.startRow = gBlock.normStartRow
		gBlock.startCol = gBlock.normStartCol
		gBlock.endRow = gBlock.normEndRow
		gBlock.endCol = gBlock.normEndCol
		gBlock.blockMode = blockModeSolidified
		gBlock.mu.Unlock()
	}
}

func updateSelectingBlockCursor() {
	if getBlockMode() == blockModeSelecting {
		cr, cc := getCurPos()
		gBlock.mu.Lock()
		gBlock.endRow = cr
		gBlock.endCol = cc
		gBlock.mu.Unlock()
		normalizeBlockBounds()
	}
}

func normalizeBlockBounds() {
	gBlock.mu.Lock()
	defer gBlock.mu.Unlock()

	if gBlock.blockMode == blockModeOff {
		gBlock.normStartRow = 0
		gBlock.normStartCol = 0
		gBlock.normEndRow = 0
		gBlock.normEndCol = 0
		return
	}

	sr, sc := gBlock.startRow, gBlock.startCol
	er, ec := gBlock.endRow, gBlock.endCol

	if sr < er || (sr == er && sc <= ec) {
		gBlock.normStartRow = sr
		gBlock.normStartCol = sc
		gBlock.normEndRow = er
		gBlock.normEndCol = ec
	} else {
		gBlock.normStartRow = er
		gBlock.normStartCol = ec + 1
		gBlock.normEndRow = sr
		gBlock.normEndCol = sc + 1
	}
}

func getNormBounds() (int, int, int, int) {
	gBlock.mu.Lock()
	defer gBlock.mu.Unlock()
	return gBlock.normStartRow, gBlock.normStartCol,
		gBlock.normEndRow, gBlock.normEndCol
}

func isLineInBlock(row int) int {
	if getBlockMode() == blockModeOff {
		return 0
	}
	sr, _, er, _ := getNormBounds()
	if row >= sr && row <= er {
		return 1
	}
	return 0
}

func isCharInBlock(row, col int) int {
	if getBlockMode() == blockModeOff {
		return 0
	}
	sr, sc, er, ec := getNormBounds()
	if row < sr || row > er {
		return 0
	}
	if row == sr && row == er {
		if col >= sc && col < ec {
			return 1
		}
		return 0
	}
	if row == sr {
		if col >= sc {
			return 1
		}
		return 0
	}
	if row == er {
		if col < ec {
			return 1
		}
		return 0
	}
	return 1
}

func isCursorInBlock() int {
	if getBlockMode() == blockModeOff {
		return 0
	}
	cr, cc := getCurPos()
	return isCharInBlock(cr, cc)
}

func getSelectedText() string {
	if getBlockMode() == blockModeOff {
		return ""
	}
	sr, sc, er, ec := getNormBounds()
	cr, cc := getCurPos()
	if cr < sr || cr > er ||
		(cr == sr && cc < sc) ||
		(cr == er && cc > ec) {
		cancelBlock()
		return ""
	}
	packLine(cr)

	line := getLineBytes(sr)
	startCol := sc
	if startCol > len(line) {
		startCol = len(line)
	}
	endCol := ec
	if sr != er {
		endCol = len(line)
	} else if endCol > len(line) {
		endCol = len(line)
	}
	if endCol > startCol {
		length := endCol - startCol
		if length > 63 {
			length = 63
		}
		return string(line[startCol : startCol+length])
	}
	return ""
}

func doDeleteBlock() {
	if getBlockMode() == blockModeOff {
		return
	}
	cr, _ := getCurPos()
	packLine(cr)
	sr, sc, er, ec := getNormBounds()

	if sr == er {
		unpackLine(sr)
		gBuf.mu.Lock()
		lineLen := len(gBuf.activeLineBuf)
		s := sc
		if s > lineLen {
			s = lineLen
		}
		e := ec
		if e > lineLen {
			e = lineLen
		}
		if e > s {
			gBuf.activeLineBuf = append(
				gBuf.activeLineBuf[:s],
				gBuf.activeLineBuf[e:]...,
			)
			gBuf.activeLineDirty = 1
			gBuf.fileModified = 1
		}
		gBuf.curRow = sr
		gBuf.curCol = s
		gBuf.mu.Unlock()
		packLine(sr)
	} else {
		endLine := getLineBytes(er)
		var tail []byte
		if ec < len(endLine) {
			tail = make([]byte, len(endLine)-ec)
			copy(tail, endLine[ec:])
		}
		for r := er; r >= sr+1; r-- {
			deleteLineAt(r)
		}
		unpackLine(sr)
		gBuf.mu.Lock()
		if sc < len(gBuf.activeLineBuf) {
			gBuf.activeLineBuf = gBuf.activeLineBuf[:sc]
		}
		if len(gBuf.activeLineBuf)+len(tail) <= maxInputLineChars {
			gBuf.activeLineBuf = append(gBuf.activeLineBuf, tail...)
		}
		gBuf.activeLineDirty = 1
		gBuf.fileModified = 1
		gBuf.curRow = sr
		if sc < len(gBuf.activeLineBuf) {
			gBuf.curCol = sc
		} else {
			gBuf.curCol = len(gBuf.activeLineBuf)
		}
		gBuf.mu.Unlock()
		packLine(sr)
	}

	vis := calcVisualCol()
	gBuf.mu.Lock()
	gBuf.targetVisCol = vis
	gBuf.mu.Unlock()
	cancelBlock()
	renderAllLines()
}

func doCopyBlock() {
	mode := getBlockMode()
	if mode == blockModeOff {
		return
	}
	if mode == blockModeSelecting {
		solidifyBlock()
		if getBlockMode() == blockModeOff {
			return
		}
	}
	if isCursorInBlock() != 0 {
		return
	}

	cr, _ := getCurPos()
	packLine(cr)
	sr, sc, er, ec := getNormBounds()

	var extracted []byte
	for r := sr; r <= er; r++ {
		line := getLineBytes(r)
		cStart := 0
		if r == sr {
			cStart = sc
			if cStart > len(line) {
				cStart = len(line)
			}
		}
		cEnd := len(line)
		if r == er {
			cEnd = ec
			if cEnd > len(line) {
				cEnd = len(line)
			}
		}
		if cEnd > cStart {
			extracted = append(extracted, line[cStart:cEnd]...)
		}
		if r < er {
			extracted = append(extracted, '\n')
		}
	}

	if len(extracted) == 0 {
		return
	}

	for _, ch := range extracted {
		if ch == '\n' {
			row, col := getCurPos()
			packLine(row)
			line := getLineBytes(row)
			splitCol := col
			if splitCol > len(line) {
				splitCol = len(line)
			}
			left := make([]byte, splitCol)
			copy(left, line[:splitCol])
			right := make([]byte, len(line)-splitCol)
			copy(right, line[splitCol:])
			if insertLineAt(row+1, right) == 0 {
				setLineBytes(row, left)
				gBuf.mu.Lock()
				gBuf.curRow = row + 1
				gBuf.curCol = 0
				gBuf.fileModified = 1
				gBuf.mu.Unlock()
				unpackLine(row + 1)
			}
		} else {
			insertChar(ch)
		}
	}

	row, _ := getCurPos()
	packLine(row)
	vis := calcVisualCol()
	gBuf.mu.Lock()
	gBuf.targetVisCol = vis
	gBuf.mu.Unlock()
	renderAllLines()
}

func doMoveBlock() {
	mode := getBlockMode()
	if mode == blockModeOff {
		return
	}
	if mode == blockModeSelecting {
		solidifyBlock()
		if getBlockMode() == blockModeOff {
			return
		}
	}
	if isCursorInBlock() != 0 {
		return
	}

	origCr, origCc := getCurPos()
	packLine(origCr)
	sr, sc, er, ec := getNormBounds()

	var extracted []byte
	for r := sr; r <= er; r++ {
		line := getLineBytes(r)
		cStart := 0
		if r == sr {
			cStart = sc
			if cStart > len(line) {
				cStart = len(line)
			}
		}
		cEnd := len(line)
		if r == er {
			cEnd = ec
			if cEnd > len(line) {
				cEnd = len(line)
			}
		}
		if cEnd > cStart {
			extracted = append(extracted, line[cStart:cEnd]...)
		}
		if r < er {
			extracted = append(extracted, '\n')
		}
	}

	if len(extracted) == 0 {
		return
	}

	targetRow := origCr
	targetCol := origCc
	if origCr > er || (origCr == er && origCc >= ec) {
		if origCr == er {
			if sr == er {
				diff := ec - sc
				if origCc > diff {
					targetCol = origCc - diff
				} else {
					targetCol = 0
				}
			} else {
				targetRow = sr
				diff := 0
				if origCc > ec {
					diff = origCc - ec
				}
				targetCol = sc + diff
			}
		} else {
			diff := er - sr
			if origCr > diff {
				targetRow = origCr - diff
			} else {
				targetRow = 0
			}
		}
	}

	doDeleteBlock()

	gBuf.mu.Lock()
	tot := len(gBuf.lines)
	if targetRow >= tot {
		if tot > 0 {
			targetRow = tot - 1
		} else {
			targetRow = 0
		}
	}
	gBuf.curRow = targetRow
	gBuf.mu.Unlock()
	unpackLine(targetRow)

	gBuf.mu.Lock()
	if targetCol > len(gBuf.activeLineBuf) {
		targetCol = len(gBuf.activeLineBuf)
	}
	gBuf.curCol = targetCol
	gBuf.mu.Unlock()

	newSr := targetRow
	newSc := targetCol

	for _, ch := range extracted {
		if ch == '\n' {
			row, col := getCurPos()
			packLine(row)
			line := getLineBytes(row)
			splitCol := col
			if splitCol > len(line) {
				splitCol = len(line)
			}
			left := make([]byte, splitCol)
			copy(left, line[:splitCol])
			right := make([]byte, len(line)-splitCol)
			copy(right, line[splitCol:])
			if insertLineAt(row+1, right) == 0 {
				setLineBytes(row, left)
				gBuf.mu.Lock()
				gBuf.curRow = row + 1
				gBuf.curCol = 0
				gBuf.fileModified = 1
				gBuf.mu.Unlock()
				unpackLine(row + 1)
			}
		} else {
			insertChar(ch)
		}
	}

	endR, endC := getCurPos()
	packLine(endR)
	setBlockBounds(blockModeSolidified, newSr, newSc, endR, endC)

	gBuf.mu.Lock()
	gBuf.curRow = newSr
	gBuf.curCol = newSc
	gBuf.mu.Unlock()
	unpackLine(newSr)
	vis := calcVisualCol()
	gBuf.mu.Lock()
	gBuf.targetVisCol = vis
	gBuf.mu.Unlock()
	renderAllLines()
}

func doBlockMenuPopup() {
	if getBlockMode() == blockModeOff {
		return
	}
	sr, sc, er, ec := getNormBounds()
	mode := getBlockMode()
	activeRows, activeCols := getActiveDims()

	width := uint8(50)
	height := uint8(7)
	availRows := activeRows
	if availRows > 0 {
		availRows--
	}
	top := uint8(1)
	if availRows > height {
		top = ((availRows - height) / 2) + 1
	}
	left := uint8(1)
	if activeCols > width {
		left = ((activeCols - width) / 2) + 1
	}

	modalDrawFrame(top, left, width, height, "Block Operations")

	prefix := "Selection:"
	if mode == blockModeSolidified {
		prefix = "Marked Block:"
	}

	var line4 string
	if sr == er {
		chars := ec - sc
		if chars < 0 {
			chars = 0
		}
		unit := "chars"
		if chars == 1 {
			unit = "char"
		}
		line4 = fmt.Sprintf("  %s %d %s", prefix, chars, unit)
	} else {
		lines := (er - sr) + 1
		unit := "lines"
		if lines == 1 {
			unit = "line"
		}
		line4 = fmt.Sprintf("  %s %d %s", prefix, lines, unit)
	}

	line5 := "  [Enter]=Lock/Set  [^X]=Move  [^D]=Del"
	if mode == blockModeSolidified {
		line5 = "  [^C]=Copy Block  [^X]=Move  [^D]=Del"
	}
	line6 := "  [^S]=Save  [^B]=Clear  [ESC]=Close"

	innerW := int(width - 2)
	halConsoleLocate(top+3, left+1)
	halConsolePuts(fmt.Sprintf("%-*s", innerW, line4))
	halConsoleLocate(top+4, left+1)
	halConsolePuts(fmt.Sprintf("%-*s", innerW, line5))
	halConsoleLocate(top+5, left+1)
	halConsolePuts(fmt.Sprintf("%-*s", innerW, line6))
	halConsoleSetCursorVis(0)

	for {
		k := halKeyboardWaitKey()
		if k == keyEsc {
			halConsoleSetCursorVis(1)
			renderAllLines()
			return
		}
		if k == keyEnter && mode == blockModeSelecting {
			halConsoleSetCursorVis(1)
			solidifyBlock()
			renderAllLines()
			return
		}
		if k == keyCtrlB || k == 'b' || k == 'B' {
			halConsoleSetCursorVis(1)
			cancelBlock()
			return
		}
		if k == keyCtrlC || k == 'c' || k == 'C' {
			halConsoleSetCursorVis(1)
			if mode == blockModeSelecting {
				solidifyBlock()
			}
			if getBlockMode() != blockModeOff {
				doCopyBlock()
			} else {
				renderAllLines()
			}
			return
		}
		if k == keyCtrlX || k == 'x' || k == 'X' ||
			k == 'm' || k == 'M' {
			halConsoleSetCursorVis(1)
			if mode == blockModeSelecting {
				solidifyBlock()
			}
			if getBlockMode() != blockModeOff {
				doMoveBlock()
			} else {
				renderAllLines()
			}
			return
		}
		if k == keyCtrlD || k == keyDel || k == 'd' || k == 'D' {
			halConsoleSetCursorVis(1)
			doDeleteBlock()
			return
		}
		if k == keyCtrlS || k == 's' || k == 'S' {
			halConsoleSetCursorVis(1)
			if mode == blockModeSelecting {
				solidifyBlock()
			}
			if getBlockMode() != blockModeOff {
				fname := uiBrowserSaveBlockDialog()
				if fname != "" {
					cr, _ := getCurPos()
					packLine(cr)
					if blockSaveToFile(fname) == 0 {
						renderAllLines()
						modalNotifyStatus(
							"Save Complete",
							"Block saved to disk.",
						)
					}
				}
			}
			renderAllLines()
			return
		}
		if k == keyCtrlO || k == 'r' || k == 'R' {
			halConsoleSetCursorVis(1)
			if fname := uiBrowserInsertDialog(); fname != "" {
				cancelBlock()
				cr, _ := getCurPos()
				packLine(cr)
				fileInsert(fname)
			}
			renderAllLines()
			return
		}
	}
}

func blockSaveToFile(filename string) int {
	if getBlockMode() == blockModeOff || filename == "" {
		return -1
	}
	sr, _, er, _ := getNormBounds()
	cr, _ := getCurPos()
	packLine(cr)

	gBuf.mu.Lock()
	tot := len(gBuf.lines)
	if tot == 0 {
		gBuf.mu.Unlock()
		return -1
	}
	if sr >= tot {
		sr = tot - 1
	}
	if er >= tot {
		er = tot - 1
	}
	if sr > er {
		gBuf.mu.Unlock()
		return -1
	}

	var data []byte
	isCPM := gBuf.fileFormat == fmtCPM
	for r := sr; r <= er; r++ {
		data = append(data, gBuf.lines[r]...)
		if isCPM {
			data = append(data, '\r', '\n')
		} else {
			data = append(data, '\n')
		}
	}
	gBuf.mu.Unlock()

	savePath := resolveSavePath(filename)
	if err := os.WriteFile(savePath, data, 0644); err != nil {
		modalAlert("Save Error", "Failed to write block file.", "")
		return -1
	}
	return 0
}
