// editor.go - Core editor navigation, text mutation, and command dispatch.
// Part of SE.COM / Linux Native Go Profile (se-go).
// Adheres strictly to UI_UX_DESIGN.md Section 6 and Section 10.

package main

func editorSyncGeometry() {
	rows, cols := halConsoleGetSize()
	r := rows24
	if rows >= 10 {
		r = int(rows)
	}
	c := cols80
	if cols >= 40 {
		c = int(cols)
	}
	setActiveDims(uint8(r), uint8(c))
}

func editorApplyWinch() {
	nr, nc := halConsoleGetNativeSize()
	switch gConfig.screenMode {
	case modeNative:
		r := rows24
		if nr >= rows24 {
			r = int(nr)
		}
		c := cols80
		if nc >= cols80 {
			c = int(nc)
		}
		setActiveDims(uint8(r), uint8(c))
	case mode120x40:
		setActiveDims(rows40, cols120)
	default:
		setActiveDims(rows24, cols80)
	}
	constrainCursorViewport()
}

func constrainCursorViewport() {
	_, _, textRows := getActiveDimsWithText()
	tRows := int(textRows)
	if tRows < 1 {
		tRows = 1
	}

	newRow := -1
	gBuf.mu.Lock()
	tot := len(gBuf.lines)
	if tot == 0 {
		gBuf.mu.Unlock()
		return
	}
	if gBuf.curRow >= tot {
		gBuf.curRow = tot - 1
		newRow = gBuf.curRow
	}
	if gBuf.curRow < gBuf.viewTopRow {
		clamped := gBuf.viewTopRow
		if clamped >= tot {
			clamped = tot - 1
		}
		gBuf.curRow = clamped
		newRow = clamped
	} else if gBuf.curRow >= gBuf.viewTopRow+tRows {
		clamped := gBuf.viewTopRow + tRows - 1
		if clamped >= tot {
			clamped = tot - 1
		}
		gBuf.curRow = clamped
		newRow = clamped
	}
	gBuf.mu.Unlock()

	if newRow >= 0 {
		unpackLine(newRow)
		adjustColToTarget()
	}
	updateHorizontalPan()
}

func editorJumpToLine(target int) {
	if target <= 0 {
		return
	}
	cr, _ := getCurPos()
	packLine(cr)

	_, _, textRows := getActiveDimsWithText()
	tRows := int(textRows)
	if tRows < 1 {
		tRows = 1
	}

	gBuf.mu.Lock()
	tot := len(gBuf.lines)
	if tot < 1 {
		tot = 1
	}
	clamped := target
	if clamped > tot {
		clamped = tot
	}
	newRow := clamped - 1
	gBuf.curRow = newRow
	gBuf.curCol = 0
	gBuf.targetVisCol = 0
	gBuf.viewLeftCol = 0
	if gBuf.curRow < gBuf.viewTopRow ||
		gBuf.curRow >= gBuf.viewTopRow+tRows {
		half := tRows / 2
		vtop := gBuf.curRow - half
		if vtop < 0 {
			vtop = 0
		}
		gBuf.viewTopRow = vtop
	}
	gBuf.mu.Unlock()

	unpackLine(newRow)
	updateHorizontalPan()
}

func editorInit() {
	editorApplyWinch()
	setIsSplashScreen(1)
	setExitFlag(0)
	setBlockBounds(blockModeOff, 0, 0, 0, 0)
}

func calcVisualCol() int {
	tabW := int(gConfig.tabWidth)
	if tabW == 0 {
		tabW = 8
	}
	gBuf.mu.Lock()
	maxIdx := gBuf.curCol
	if maxIdx > len(gBuf.activeLineBuf) {
		maxIdx = len(gBuf.activeLineBuf)
	}
	vis := 0
	for i := 0; i < maxIdx; i++ {
		if gBuf.activeLineBuf[i] == '\t' {
			spaces := tabW - (vis % tabW)
			vis += spaces
		} else {
			vis++
		}
	}
	gBuf.mu.Unlock()
	return vis
}

func adjustColToTarget() {
	tabW := int(gConfig.tabWidth)
	if tabW == 0 {
		tabW = 8
	}
	gBuf.mu.Lock()
	tgt := gBuf.targetVisCol
	lineLen := len(gBuf.activeLineBuf)
	visAcc := 0
	charIdx := 0
	for charIdx < lineLen && visAcc < tgt {
		if gBuf.activeLineBuf[charIdx] == '\t' {
			spaces := tabW - (visAcc % tabW)
			visAcc += spaces
			charIdx++
		} else {
			visAcc++
			charIdx++
		}
	}
	gBuf.curCol = charIdx
	gBuf.mu.Unlock()
}

func updateHorizontalPan() int {
	_, activeCols := getActiveDims()
	cols := int(activeCols)
	panStep := 40
	visCol := calcVisualCol()

	gBuf.mu.Lock()
	oldPan := gBuf.viewLeftCol
	viewRight := gBuf.viewLeftCol + cols

	if visCol == viewRight-1 &&
		gBuf.curCol < len(gBuf.activeLineBuf) &&
		(gBuf.curCol+1) < len(gBuf.activeLineBuf) {
		gBuf.viewLeftCol += panStep
		viewRight = gBuf.viewLeftCol + cols
	}

	for visCol >= viewRight {
		gBuf.viewLeftCol += panStep
		viewRight = gBuf.viewLeftCol + cols
	}

	if gBuf.viewLeftCol+cols > maxLineChars {
		if maxLineChars > cols {
			gBuf.viewLeftCol = maxLineChars - cols
		} else {
			gBuf.viewLeftCol = 0
		}
	}

	if gBuf.viewLeftCol > 0 && visCol <= gBuf.viewLeftCol {
		if visCol > 0 {
			gBuf.viewLeftCol = ((visCol - 1) / panStep) * panStep
		} else {
			gBuf.viewLeftCol = 0
		}
	}

	pan := gBuf.viewLeftCol
	gBuf.mu.Unlock()

	if pan != oldPan {
		return 1
	}
	return 0
}

func doArrowLeft() {
	cr, col := getCurPos()
	if col > 0 {
		gBuf.mu.Lock()
		gBuf.curCol = col - 1
		gBuf.mu.Unlock()

		vis := calcVisualCol()
		gBuf.mu.Lock()
		gBuf.targetVisCol = vis
		gBuf.mu.Unlock()

		updateSelectingBlockCursor()
		if updateHorizontalPan() != 0 ||
			getBlockMode() == blockModeSelecting {
			renderAllLines()
		} else {
			renderStatusBar()
			locateCursor()
		}
	} else if cr > 0 {
		packLine(cr)
		newRow := cr - 1
		scrolled := false
		gBuf.mu.Lock()
		gBuf.curRow = newRow
		if newRow < gBuf.viewTopRow {
			gBuf.viewTopRow = newRow
			scrolled = true
		}
		gBuf.mu.Unlock()

		unpackLine(newRow)
		gBuf.mu.Lock()
		gBuf.curCol = len(gBuf.activeLineBuf)
		gBuf.mu.Unlock()

		vis := calcVisualCol()
		gBuf.mu.Lock()
		gBuf.targetVisCol = vis
		gBuf.mu.Unlock()

		updateSelectingBlockCursor()
		if updateHorizontalPan() != 0 || scrolled ||
			getBlockMode() == blockModeSelecting {
			renderAllLines()
		} else {
			renderStatusBar()
			locateCursor()
		}
	} else {
		renderStatusBar()
		locateCursor()
	}
}

func doArrowRight() {
	cr, col := getCurPos()
	gBuf.mu.Lock()
	lineLen := len(gBuf.activeLineBuf)
	gBuf.mu.Unlock()
	tot := getTotalLines()

	if col < lineLen {
		gBuf.mu.Lock()
		gBuf.curCol = col + 1
		gBuf.mu.Unlock()

		vis := calcVisualCol()
		gBuf.mu.Lock()
		gBuf.targetVisCol = vis
		gBuf.mu.Unlock()

		updateSelectingBlockCursor()
		if updateHorizontalPan() != 0 ||
			getBlockMode() == blockModeSelecting {
			renderAllLines()
		} else {
			renderStatusBar()
			locateCursor()
		}
	} else if cr+1 < tot {
		packLine(cr)
		newRow := cr + 1
		_, _, textRows := getActiveDimsWithText()
		tRows := int(textRows)
		scrolled := false
		gBuf.mu.Lock()
		gBuf.curRow = newRow
		gBuf.curCol = 0
		gBuf.targetVisCol = 0
		if newRow >= gBuf.viewTopRow+tRows {
			gBuf.viewTopRow = newRow + 1 - tRows
			scrolled = true
		}
		gBuf.mu.Unlock()

		unpackLine(newRow)
		updateSelectingBlockCursor()
		if updateHorizontalPan() != 0 || scrolled ||
			getBlockMode() == blockModeSelecting {
			renderAllLines()
		} else {
			renderStatusBar()
			locateCursor()
		}
	} else {
		renderStatusBar()
		locateCursor()
	}
}

func doArrowUp() {
	cr, _ := getCurPos()
	if cr == 0 {
		renderStatusBar()
		locateCursor()
		return
	}
	packLine(cr)

	newRow := cr - 1
	gBuf.mu.Lock()
	gBuf.curRow = newRow
	if newRow < gBuf.viewTopRow {
		gBuf.viewTopRow = newRow
	}
	gBuf.mu.Unlock()

	unpackLine(newRow)
	adjustColToTarget()
	updateSelectingBlockCursor()
	updateHorizontalPan()
	renderAllLines()
}

func doArrowDown() {
	cr, _ := getCurPos()
	tot := getTotalLines()
	if cr+1 >= tot {
		renderStatusBar()
		locateCursor()
		return
	}
	packLine(cr)

	_, _, textRows := getActiveDimsWithText()
	tRows := int(textRows)

	newRow := cr + 1
	gBuf.mu.Lock()
	gBuf.curRow = newRow
	if newRow >= gBuf.viewTopRow+tRows {
		gBuf.viewTopRow = newRow + 1 - tRows
	}
	gBuf.mu.Unlock()

	unpackLine(newRow)
	adjustColToTarget()
	updateSelectingBlockCursor()
	updateHorizontalPan()
	renderAllLines()
}

func doPageUp() {
	cr, _ := getCurPos()
	packLine(cr)

	_, _, textRows := getActiveDimsWithText()
	tRows := int(textRows)
	step := tRows - 1
	if step < 1 {
		step = 1
	}

	gBuf.mu.Lock()
	newRow := cr - step
	if newRow < 0 {
		newRow = 0
	}
	gBuf.curRow = newRow
	if gBuf.viewTopRow >= step {
		gBuf.viewTopRow -= step
	} else {
		gBuf.viewTopRow = 0
	}
	if gBuf.curRow < gBuf.viewTopRow {
		gBuf.viewTopRow = gBuf.curRow
	}
	gBuf.mu.Unlock()

	unpackLine(newRow)
	adjustColToTarget()
	updateHorizontalPan()
	renderAllLines()
}

func doPageDown() {
	cr, _ := getCurPos()
	packLine(cr)

	_, _, textRows := getActiveDimsWithText()
	tRows := int(textRows)
	step := tRows - 1
	if step < 1 {
		step = 1
	}
	tot := getTotalLines()

	gBuf.mu.Lock()
	newRow := cr + step
	if newRow >= tot {
		newRow = tot - 1
		if newRow < 0 {
			newRow = 0
		}
	}
	gBuf.curRow = newRow
	gBuf.viewTopRow += step
	if gBuf.viewTopRow+tRows > tot {
		if tot > tRows {
			gBuf.viewTopRow = tot - tRows
		} else {
			gBuf.viewTopRow = 0
		}
	}
	if gBuf.curRow >= gBuf.viewTopRow+tRows {
		gBuf.viewTopRow = gBuf.curRow + 1 - tRows
	}
	gBuf.mu.Unlock()

	unpackLine(newRow)
	adjustColToTarget()
	updateHorizontalPan()
	renderAllLines()
}

func doCtrlAHome() {
	gBuf.mu.Lock()
	gBuf.curCol = 0
	gBuf.targetVisCol = 0
	gBuf.mu.Unlock()

	if updateHorizontalPan() != 0 ||
		getBlockMode() == blockModeSelecting {
		renderAllLines()
	} else {
		renderStatusBar()
		locateCursor()
	}
}

func doCtrlEEnd() {
	gBuf.mu.Lock()
	gBuf.curCol = len(gBuf.activeLineBuf)
	gBuf.mu.Unlock()

	vis := calcVisualCol()
	gBuf.mu.Lock()
	gBuf.targetVisCol = vis
	gBuf.mu.Unlock()

	if updateHorizontalPan() != 0 ||
		getBlockMode() == blockModeSelecting {
		renderAllLines()
	} else {
		renderStatusBar()
		locateCursor()
	}
}

func doCtrlTTop() {
	cr, _ := getCurPos()
	packLine(cr)

	gBuf.mu.Lock()
	gBuf.curRow = 0
	gBuf.curCol = 0
	gBuf.targetVisCol = 0
	gBuf.viewTopRow = 0
	gBuf.viewLeftCol = 0
	gBuf.mu.Unlock()

	unpackLine(0)
	renderAllLines()
}

func doCtrlGBottom() {
	cr, _ := getCurPos()
	packLine(cr)

	_, _, textRows := getActiveDimsWithText()
	tRows := int(textRows)

	gBuf.mu.Lock()
	tot := len(gBuf.lines)
	newRow := tot - 1
	if newRow < 0 {
		newRow = 0
	}
	gBuf.curRow = newRow
	gBuf.curCol = 0
	gBuf.targetVisCol = 0
	gBuf.viewLeftCol = 0
	if tot > tRows {
		gBuf.viewTopRow = tot - tRows
	} else {
		gBuf.viewTopRow = 0
	}
	gBuf.mu.Unlock()

	unpackLine(newRow)
	renderAllLines()
}

func insertChar(c byte) {
	if getBlockMode() == blockModeSelecting {
		cancelBlock()
	}

	gBuf.mu.Lock()
	row := gBuf.curRow
	if gBuf.insertMode != 0 {
		if len(gBuf.activeLineBuf) >= maxInputLineChars {
			gBuf.mu.Unlock()
			return
		}
		col := gBuf.curCol
		if col > len(gBuf.activeLineBuf) {
			col = len(gBuf.activeLineBuf)
		}
		gBuf.activeLineBuf = append(
			gBuf.activeLineBuf[:col],
			append([]byte{c}, gBuf.activeLineBuf[col:]...)...,
		)
		gBuf.curCol = col + 1
	} else {
		col := gBuf.curCol
		if col >= maxInputLineChars {
			gBuf.mu.Unlock()
			return
		}
		if col == len(gBuf.activeLineBuf) {
			gBuf.activeLineBuf = append(gBuf.activeLineBuf, c)
		} else if col < len(gBuf.activeLineBuf) {
			gBuf.activeLineBuf[col] = c
		}
		gBuf.curCol = col + 1
	}
	gBuf.activeLineDirty = 1
	gBuf.fileModified = 1
	gBuf.mu.Unlock()

	vis := calcVisualCol()
	gBuf.mu.Lock()
	gBuf.targetVisCol = vis
	gBuf.mu.Unlock()

	if updateHorizontalPan() != 0 {
		renderAllLines()
	} else {
		renderLine(row)
		renderStatusBar()
		locateCursor()
	}
}

func doEnterSplit() {
	if getBlockMode() == blockModeSelecting {
		solidifyBlock()
		renderStatusBar()
		locateCursor()
		return
	}
	if getBlockMode() == blockModeSolidified {
		cancelBlock()
	}

	cr, cc := getCurPos()
	line := getLineBytes(cr)

	var indent []byte
	if gConfig.autoIndent != 0 {
		limit := cc
		if limit > len(line) {
			limit = len(line)
		}
		for i := 0; i < limit; i++ {
			ch := line[i]
			if ch == ' ' || ch == '\t' {
				indent = append(indent, ch)
			} else {
				break
			}
		}
	}

	tail := line
	if cc < len(line) {
		tail = line[cc:]
	} else {
		tail = nil
	}

	nextLine := append([]byte(nil), indent...)
	avail := maxLineChars - len(nextLine)
	if avail > 0 && len(tail) > 0 {
		tLen := len(tail)
		if tLen > avail {
			tLen = avail
		}
		nextLine = append(nextLine, tail[:tLen]...)
	}

	gBuf.mu.Lock()
	col := cc
	if col > len(gBuf.activeLineBuf) {
		col = len(gBuf.activeLineBuf)
	}
	gBuf.activeLineBuf = gBuf.activeLineBuf[:col]
	gBuf.activeLineDirty = 1
	gBuf.mu.Unlock()
	packLine(cr)

	if insertLineAt(cr+1, nextLine) == 0 {
		_, _, textRows := getActiveDimsWithText()
		tRows := int(textRows)
		newRow := cr + 1

		gBuf.mu.Lock()
		gBuf.curRow = newRow
		if newRow >= gBuf.viewTopRow+tRows {
			gBuf.viewTopRow = newRow + 1 - tRows
		}
		gBuf.curCol = len(indent)
		gBuf.fileModified = 1
		gBuf.mu.Unlock()

		unpackLine(newRow)
		vis := calcVisualCol()
		gBuf.mu.Lock()
		gBuf.targetVisCol = vis
		gBuf.mu.Unlock()

		updateHorizontalPan()
		renderAllLines()
	}
}

func doBackspace() {
	if getBlockMode() == blockModeSelecting {
		cancelBlock()
		return
	}
	if getBlockMode() == blockModeSolidified {
		cancelBlock()
	}

	cr, cc := getCurPos()
	if cc > 0 {
		gBuf.mu.Lock()
		col := cc
		if col > len(gBuf.activeLineBuf) {
			col = len(gBuf.activeLineBuf)
		}
		if col > 0 {
			gBuf.activeLineBuf = append(
				gBuf.activeLineBuf[:col-1],
				gBuf.activeLineBuf[col:]...,
			)
			gBuf.curCol = col - 1
			gBuf.activeLineDirty = 1
			gBuf.fileModified = 1
		}
		gBuf.mu.Unlock()

		vis := calcVisualCol()
		gBuf.mu.Lock()
		gBuf.targetVisCol = vis
		gBuf.mu.Unlock()

		if updateHorizontalPan() != 0 {
			renderAllLines()
		} else {
			renderLine(cr)
			renderStatusBar()
			locateCursor()
		}
	} else if cr > 0 {
		prevLen := getLineLen(cr - 1)
		packLine(cr)
		currLine := getLineBytes(cr)
		prevLine := getLineBytes(cr - 1)

		merged := append([]byte(nil), prevLine...)
		avail := maxLineChars - len(merged)
		if avail > 0 && len(currLine) > 0 {
			cLen := len(currLine)
			if cLen > avail {
				cLen = avail
			}
			merged = append(merged, currLine[:cLen]...)
		}

		gBuf.mu.Lock()
		gBuf.lines[cr-1] = merged
		gBuf.lines = append(gBuf.lines[:cr], gBuf.lines[cr+1:]...)
		newRow := cr - 1
		gBuf.curRow = newRow
		gBuf.curCol = prevLen
		gBuf.fileModified = 1
		if newRow < gBuf.viewTopRow {
			gBuf.viewTopRow = newRow
		}
		gBuf.mu.Unlock()

		unpackLine(newRow)
		vis := calcVisualCol()
		gBuf.mu.Lock()
		gBuf.targetVisCol = vis
		gBuf.mu.Unlock()

		updateHorizontalPan()
		renderAllLines()
	}
}

func doDelete() {
	if getBlockMode() != blockModeOff {
		doDeleteBlock()
		return
	}

	cr, cc := getCurPos()
	gBuf.mu.Lock()
	lineLen := len(gBuf.activeLineBuf)
	if cc < lineLen {
		gBuf.activeLineBuf = append(
			gBuf.activeLineBuf[:cc],
			gBuf.activeLineBuf[cc+1:]...,
		)
		gBuf.activeLineDirty = 1
		gBuf.fileModified = 1
		gBuf.mu.Unlock()

		renderLine(cr)
		renderStatusBar()
		locateCursor()
	} else {
		gBuf.mu.Unlock()
		tot := getTotalLines()
		if cr+1 < tot {
			packLine(cr)
			currLine := getLineBytes(cr)
			nextLine := getLineBytes(cr + 1)

			merged := append([]byte(nil), currLine...)
			avail := maxLineChars - len(merged)
			if avail > 0 && len(nextLine) > 0 {
				nLen := len(nextLine)
				if nLen > avail {
					nLen = avail
				}
				merged = append(merged, nextLine[:nLen]...)
			}

			gBuf.mu.Lock()
			gBuf.lines[cr] = merged
			tailLines := gBuf.lines[cr+2:]
			gBuf.lines = append(gBuf.lines[:cr+1], tailLines...)
			gBuf.fileModified = 1
			gBuf.mu.Unlock()

			unpackLine(cr)
			renderAllLines()
		}
	}
}

func editorHandleKey(k uint8) {
	switch k {
	case keyUp:
		doArrowUp()
	case keyDown:
		doArrowDown()
	case keyLeft:
		doArrowLeft()
	case keyRight:
		doArrowRight()
	case keyShiftUp:
		if getBlockMode() == blockModeOff {
			startNewBlockAtCursor()
		} else if getBlockMode() == blockModeSolidified {
			cancelBlock()
			startNewBlockAtCursor()
		}
		doArrowUp()
	case keyShiftDown:
		if getBlockMode() == blockModeOff {
			startNewBlockAtCursor()
		} else if getBlockMode() == blockModeSolidified {
			cancelBlock()
			startNewBlockAtCursor()
		}
		doArrowDown()
	case keyShiftLeft:
		if getBlockMode() == blockModeOff {
			startNewBlockAtCursor()
		} else if getBlockMode() == blockModeSolidified {
			cancelBlock()
			startNewBlockAtCursor()
		}
		doArrowLeft()
	case keyShiftRight:
		if getBlockMode() == blockModeOff {
			startNewBlockAtCursor()
		} else if getBlockMode() == blockModeSolidified {
			cancelBlock()
			startNewBlockAtCursor()
		}
		doArrowRight()
	case keyPgUp, keyCtrlU:
		doPageUp()
	case keyPgDn, keyCtrlV:
		doPageDown()
	case keyHome, keyCtrlA:
		doCtrlAHome()
	case keyEnd, keyCtrlE:
		doCtrlEEnd()
	case keyBs:
		doBackspace()
	case keyDel, keyCtrlD:
		doDelete()
	case keyEnter:
		doEnterSplit()
	case keyTab:
		if getBlockMode() == blockModeSelecting {
			cancelBlock()
			renderStatusBar()
			locateCursor()
		} else {
			if getBlockMode() == blockModeSolidified {
				cancelBlock()
			}
			insertChar('\t')
		}
	case keyIns:
		gBuf.mu.Lock()
		if gBuf.insertMode != 0 {
			gBuf.insertMode = 0
		} else {
			gBuf.insertMode = 1
		}
		gBuf.mu.Unlock()
		renderStatusBar()
		locateCursor()
	case keyCtrlB:
		toggleBlockMode()
		renderAllLines()
	case keyCtrlC:
		doCopyBlock()
	case keyCtrlX:
		doMoveBlock()
	case keyCtrlT:
		doCtrlTTop()
	case keyCtrlG:
		doCtrlGBottom()
	case keyCtrlF:
		doCtrlFFind()
	case keyCtrlN:
		doCtrlNNext()
	case keyCtrlR:
		doCtrlRReplace()
	case keyCtrlL:
		modalGotoLine()
	case keyCtrlY:
		beautifyAssemblyBuffer()
	case keyCtrlP:
		showPluginPalette()
	case keyCtrlW:
		if modalConfirmSaveChanges() != modalResCancel {
			bufferResetEmpty()
			clearScreen()
			showSplashScreen()
		}
	case keyCtrlS:
		if getBlockMode() != blockModeOff {
			if getBlockMode() == blockModeSelecting {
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
		} else {
			cr, _ := getCurPos()
			packLine(cr)
			gBuf.mu.Lock()
			fmtVal := gBuf.fileFormat
			gBuf.mu.Unlock()

			if fname := uiBrowserSaveDialog(); fname != "" {
				if fileSave(fname, fmtVal) == 0 {
					renderAllLines()
					modalNotifyStatus(
						"Save Complete",
						"Document saved to disk.",
					)
				}
			}
			renderAllLines()
		}
	case keyCtrlO:
		if getBlockMode() != blockModeOff {
			if getBlockMode() == blockModeSelecting {
				solidifyBlock()
			}
			if fname := uiBrowserInsertDialog(); fname != "" {
				cancelBlock()
				cr, _ := getCurPos()
				packLine(cr)
				fileInsert(fname)
			}
			renderAllLines()
		} else {
			if modalConfirmSaveChanges() != modalResCancel {
				if fname := uiBrowserOpenDialog(); fname != "" {
					cancelBlock()
					fileLoad(fname)
					tgt := getBrowserTargetLine()
					if tgt > 0 {
						setBrowserTargetLine(0)
						editorJumpToLine(tgt)
					}
				}
				clearScreen()
				setIsSplashScreen(0)
				halConsoleSetCursorVis(1)
				renderAllLines()
			} else {
				renderAllLines()
			}
		}
	case keyCtrlK:
		if getBlockMode() != blockModeOff {
			doBlockMenuPopup()
		} else {
			showHelpScreen()
		}
	case keyCtrlQ:
		if modalConfirmSaveChanges() != modalResCancel {
			setExitFlag(1)
		} else {
			renderAllLines()
		}
	case keyEsc:
		if getBlockMode() != blockModeOff {
			cancelBlock()
		} else {
			showSplashScreen()
		}
	default:
		if k >= 32 && k <= 126 {
			if getBlockMode() == blockModeSelecting {
				cancelBlock()
				renderStatusBar()
				locateCursor()
			} else {
				if getBlockMode() == blockModeSolidified {
					cancelBlock()
				}
				insertChar(k)
			}
		}
	}
}

func editorMainLoop() {
	for getExitFlag() == 0 {
		if getResizePending() {
			setResizePending(false)
			clearScreen()
			editorApplyWinch()
			if getIsSplashScreen() != 0 {
				showSplashScreen()
			} else {
				renderAllLines()
			}
		}

		if getIsSplashScreen() != 0 {
			showSplashScreen()
			if getExitFlag() != 0 {
				break
			}
			continue
		}

		k := halKeyboardGetKey()
		if k == 0 {
			continue
		}
		editorHandleKey(k)
	}
}
