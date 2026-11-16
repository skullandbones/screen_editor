// hal.go - Linux Hardware Abstraction Layer (Console, Keyboard, Storage).
// Part of SE.COM / Linux Native Go Profile (se-go).
// Self-contained standard library implementation using Linux syscalls.

package main

import (
	"fmt"
	"os"
	"os/signal"
	"sync"
	"syscall"
	"time"
	"unsafe"
)

const (
	attrNormal  = 0
	attrInverse = 1
	attrDim     = 2
	attrBold    = 3
)

type winsize struct {
	wsRow    uint16
	wsCol    uint16
	wsXpixel uint16
	wsYpixel uint16
}

type pollFd struct {
	fd      int32
	events  int16
	revents int16
}

const pollin = 1

type consoleState struct {
	origTermios   syscall.Termios
	rawModeActive bool
	outBuf        []byte
	mu            sync.Mutex
}

var gConsole consoleState

type keyBuffer struct {
	buf  [256]byte
	head int
	tail int
	mu   sync.Mutex
}

var gKeyBuf keyBuffer

func enableRawMode() bool {
	gConsole.mu.Lock()
	defer gConsole.mu.Unlock()

	if gConsole.rawModeActive {
		return true
	}

	var term syscall.Termios
	_, _, err := syscall.Syscall6(
		syscall.SYS_IOCTL,
		uintptr(syscall.Stdin),
		uintptr(syscall.TCGETS),
		uintptr(unsafe.Pointer(&term)),
		0, 0, 0,
	)
	if err != 0 {
		return false
	}

	gConsole.origTermios = term

	raw := term
	raw.Iflag &^= syscall.BRKINT | syscall.ICRNL | syscall.INPCK |
		syscall.ISTRIP | syscall.IXON
	raw.Oflag &^= syscall.OPOST
	raw.Cflag |= syscall.CS8
	raw.Lflag &^= syscall.ECHO | syscall.ICANON | syscall.IEXTEN |
		syscall.ISIG
	raw.Cc[syscall.VMIN] = 0
	raw.Cc[syscall.VTIME] = 1

	_, _, err = syscall.Syscall6(
		syscall.SYS_IOCTL,
		uintptr(syscall.Stdin),
		uintptr(syscall.TCSETS),
		uintptr(unsafe.Pointer(&raw)),
		0, 0, 0,
	)
	if err != 0 {
		return false
	}

	gConsole.rawModeActive = true
	return true
}

func disableRawMode() {
	gConsole.mu.Lock()
	defer gConsole.mu.Unlock()

	if !gConsole.rawModeActive {
		return
	}

	syscall.Syscall6(
		syscall.SYS_IOCTL,
		uintptr(syscall.Stdin),
		uintptr(syscall.TCSETS),
		uintptr(unsafe.Pointer(&gConsole.origTermios)),
		0, 0, 0,
	)
	gConsole.rawModeActive = false
}

func halConsoleInit() {
	enableRawMode()
	halConsoleFlush()
	halConsoleSetAttr(attrNormal)
	halConsoleSetCursorVis(1)
	halConsoleClear()

	sigChan := make(chan os.Signal, 2)
	signal.Notify(
		sigChan,
		syscall.SIGWINCH,
		syscall.SIGINT,
		syscall.SIGTERM,
	)
	go func() {
		for sig := range sigChan {
			switch sig {
			case syscall.SIGWINCH:
				setResizePending(true)
			case syscall.SIGINT, syscall.SIGTERM:
				halConsoleShutdown()
				os.Exit(0)
			}
		}
	}()
}

func halConsoleShutdown() {
	halConsoleSetAttr(attrNormal)
	halConsoleSetCursorVis(1)
	halConsoleClear()
	halConsoleFlush()
	exitMsg := "\r\nExiting SE. Returned to OS prompt.\r\n"
	os.Stdout.WriteString(exitMsg)
	disableRawMode()
}

func halConsoleFlush() {
	gConsole.mu.Lock()
	defer gConsole.mu.Unlock()
	if len(gConsole.outBuf) > 0 {
		os.Stdout.Write(gConsole.outBuf)
		gConsole.outBuf = gConsole.outBuf[:0]
	}
}

func halConsolePutc(c byte) {
	gConsole.mu.Lock()
	defer gConsole.mu.Unlock()
	gConsole.outBuf = append(gConsole.outBuf, c)
	if len(gConsole.outBuf) >= 4096 {
		os.Stdout.Write(gConsole.outBuf)
		gConsole.outBuf = gConsole.outBuf[:0]
	}
}

func halConsolePuts(s string) {
	gConsole.mu.Lock()
	defer gConsole.mu.Unlock()
	gConsole.outBuf = append(gConsole.outBuf, s...)
	if len(gConsole.outBuf) >= 4096 {
		os.Stdout.Write(gConsole.outBuf)
		gConsole.outBuf = gConsole.outBuf[:0]
	}
}

func halConsoleLocate(row, col uint8) {
	halConsolePuts(fmt.Sprintf("\x1b[%d;%dH", row, col))
}

func halConsoleClear() {
	halConsolePuts("\x1b[2J\x1b[H")
}

func halConsoleClearEol() {
	halConsolePuts("\x1b[K")
}

func halConsoleSetAttr(attr uint8) {
	switch attr {
	case attrInverse:
		halConsolePuts("\x1b[7m")
	case attrDim:
		halConsolePuts("\x1b[2m")
	case attrBold:
		halConsolePuts("\x1b[1m")
	default:
		halConsolePuts("\x1b[0m")
	}
}

func halConsoleSetCursorVis(vis uint8) {
	if vis != 0 {
		halConsolePuts("\x1b[?25h")
	} else {
		halConsolePuts("\x1b[?25l")
	}
}

func halConsoleGetNativeSize() (uint8, uint8) {
	var ws winsize
	_, _, err := syscall.Syscall6(
		syscall.SYS_IOCTL,
		uintptr(syscall.Stdout),
		uintptr(syscall.TIOCGWINSZ),
		uintptr(unsafe.Pointer(&ws)),
		0, 0, 0,
	)
	r := uint8(rows24)
	c := uint8(cols80)
	if err == 0 {
		if ws.wsCol >= 40 {
			c = uint8(ws.wsCol)
		}
		if ws.wsRow >= 10 {
			r = uint8(ws.wsRow)
		}
	}
	return r, c
}

func halConsoleGetSize() (uint8, uint8) {
	switch gConfig.screenMode {
	case mode80x24:
		return rows24, cols80
	case mode120x40:
		return rows40, cols120
	default:
		return halConsoleGetNativeSize()
	}
}

func fillRawBuf(timeoutMs int) int {
	gKeyBuf.mu.Lock()
	if gKeyBuf.head < gKeyBuf.tail {
		cnt := gKeyBuf.tail - gKeyBuf.head
		gKeyBuf.mu.Unlock()
		return cnt
	}
	gKeyBuf.mu.Unlock()

	var pfd pollFd
	pfd.fd = int32(syscall.Stdin)
	pfd.events = pollin

	var pfdSlice [1]pollFd
	pfdSlice[0] = pfd

	_, _, err := syscall.Syscall6(
		syscall.SYS_POLL,
		uintptr(unsafe.Pointer(&pfdSlice[0])),
		1,
		uintptr(timeoutMs),
		0, 0, 0,
	)
	if err != 0 || (pfdSlice[0].revents&pollin) == 0 {
		return 0
	}

	var temp [256]byte
	n, readErr := syscall.Read(syscall.Stdin, temp[:])
	if readErr != nil || n <= 0 {
		return 0
	}

	gKeyBuf.mu.Lock()
	copy(gKeyBuf.buf[:n], temp[:n])
	gKeyBuf.head = 0
	gKeyBuf.tail = n
	gKeyBuf.mu.Unlock()
	return n
}

func getRawByte(timeoutMs int) int {
	gKeyBuf.mu.Lock()
	if gKeyBuf.head < gKeyBuf.tail {
		b := int(gKeyBuf.buf[gKeyBuf.head])
		gKeyBuf.head++
		gKeyBuf.mu.Unlock()
		return b
	}
	gKeyBuf.mu.Unlock()

	if fillRawBuf(timeoutMs) > 0 {
		gKeyBuf.mu.Lock()
		if gKeyBuf.head < gKeyBuf.tail {
			b := int(gKeyBuf.buf[gKeyBuf.head])
			gKeyBuf.head++
			gKeyBuf.mu.Unlock()
			return b
		}
		gKeyBuf.mu.Unlock()
	}
	return -1
}

func ungetRawByte(b int) {
	if b < 0 {
		return
	}
	gKeyBuf.mu.Lock()
	defer gKeyBuf.mu.Unlock()
	if gKeyBuf.head > 0 {
		gKeyBuf.head--
		gKeyBuf.buf[gKeyBuf.head] = byte(b)
	} else if gKeyBuf.tail < len(gKeyBuf.buf) {
		copy(gKeyBuf.buf[1:], gKeyBuf.buf[:gKeyBuf.tail])
		gKeyBuf.buf[0] = byte(b)
		gKeyBuf.tail++
	}
}

func drainCsiSequence() {
	for i := 0; i < 32; i++ {
		b := getRawByte(25)
		if b < 0 {
			break
		}
		if b == 0x1B {
			ungetRawByte(b)
			break
		}
		if b >= 0x40 && b <= 0x7E {
			break
		}
	}
}

func halKeyboardGetKey() uint8 {
	halConsoleFlush()
	b0 := getRawByte(50)
	if b0 < 0 {
		return 0
	}
	c := uint8(b0)
	if c == keyBsAlt {
		return keyBs
	}
	if c == '\n' {
		return keyEnter
	}
	if c != keyEsc {
		return c
	}

	b1 := getRawByte(25)
	if b1 < 0 {
		return keyEsc
	}

	if b1 == '<' || b1 == 't' || b1 == 'T' {
		return keyCtrlT
	}
	if b1 == '>' || b1 == 'b' || b1 == 'B' {
		return keyCtrlG
	}

	if b1 == '[' {
		b2 := getRawByte(25)
		if b2 < 0 {
			return 0
		}
		switch b2 {
		case 'A':
			return keyUp
		case 'a':
			return keyShiftUp
		case 'B':
			return keyDown
		case 'b':
			return keyShiftDown
		case 'C':
			return keyRight
		case 'c':
			return keyShiftRight
		case 'D':
			return keyLeft
		case 'd':
			return keyShiftLeft
		case 'H':
			return keyHome
		case 'F':
			return keyEnd
		case 'L', '@':
			return keyIns
		case 'I':
			return keyPgUp
		case 'G':
			return keyPgDn
		default:
			if (b2 >= '0' && b2 <= '9') || b2 == ';' {
				prefix := 0
				modifier := 0
				inModifier := false
				for b2 >= 0 &&
					((b2 >= '0' && b2 <= '9') ||
						b2 == ';') {
					if b2 == ';' {
						inModifier = true
					} else if !inModifier {
						prefix = prefix*10 +
							int(b2-'0')
					} else {
						modifier = modifier*10 +
							int(b2-'0')
					}
					b2 = getRawByte(25)
				}
				if b2 < 0 {
					return 0
				}
				switch b2 {
				case '~':
					switch prefix {
					case 1:
						if modifier == 5 {
							return keyCtrlT
						}
						return keyHome
					case 2:
						return keyIns
					case 3:
						return keyDel
					case 4:
						if modifier == 5 {
							return keyCtrlG
						}
						return keyEnd
					case 5:
						return keyPgUp
					case 6:
						return keyPgDn
					case 7:
						return keyHome
					case 8:
						return keyEnd
					default:
						return 0
					}
				case '^':
					switch prefix {
					case 7:
						return keyCtrlT
					case 8:
						return keyCtrlG
					default:
						return 0
					}
				case 'A', 'a':
					if modifier == 2 || prefix == 2 {
						return keyShiftUp
					}
					return keyUp
				case 'B', 'b':
					if modifier == 2 || prefix == 2 {
						return keyShiftDown
					}
					return keyDown
				case 'C', 'c':
					if modifier == 2 || prefix == 2 {
						return keyShiftRight
					}
					return keyRight
				case 'D', 'd':
					if modifier == 2 || prefix == 2 {
						return keyShiftLeft
					}
					return keyLeft
				case 'L', '@':
					return keyIns
				case 'I':
					return keyPgUp
				case 'G':
					return keyPgDn
				case 'H':
					if modifier == 5 {
						return keyCtrlT
					}
					return keyHome
				case 'F':
					if modifier == 5 {
						return keyCtrlG
					}
					return keyEnd
				default:
					if b2 < 0x40 || b2 > 0x7E {
						drainCsiSequence()
					}
					return 0
				}
			}
			if b2 < 0x40 || b2 > 0x7E {
				drainCsiSequence()
			}
			return 0
		}
	} else if b1 == 'O' {
		b2 := getRawByte(25)
		if b2 < 0 {
			return 0
		}
		switch b2 {
		case 'A':
			return keyUp
		case 'a':
			return keyShiftUp
		case 'B':
			return keyDown
		case 'b':
			return keyShiftDown
		case 'C':
			return keyRight
		case 'c':
			return keyShiftRight
		case 'D':
			return keyLeft
		case 'd':
			return keyShiftLeft
		case 'H':
			return keyHome
		case 'F':
			return keyEnd
		default:
			drainCsiSequence()
			return 0
		}
	}

	ungetRawByte(b1)
	return keyEsc
}

func halKeyboardPollKey() uint8 {
	return halKeyboardGetKey()
}

func halKeyboardCheckKey() int {
	gKeyBuf.mu.Lock()
	if gKeyBuf.head < gKeyBuf.tail {
		gKeyBuf.mu.Unlock()
		return 1
	}
	gKeyBuf.mu.Unlock()

	var pfd pollFd
	pfd.fd = int32(syscall.Stdin)
	pfd.events = pollin

	var pfdSlice [1]pollFd
	pfdSlice[0] = pfd

	_, _, err := syscall.Syscall6(
		syscall.SYS_POLL,
		uintptr(unsafe.Pointer(&pfdSlice[0])),
		1,
		0,
		0, 0, 0,
	)
	if err == 0 && (pfdSlice[0].revents&pollin) != 0 {
		return 1
	}
	return 0
}

func halKeyboardWaitKey() uint8 {
	for {
		k := halKeyboardGetKey()
		if k != 0 {
			return k
		}
		time.Sleep(10 * time.Millisecond)
	}
}
