// beautify.go - Built-in Z80 assembly & C code beautifier engine.
// Part of SE.COM / Linux Native Go Profile (se-go).

package main

import (
	"strings"
)

var z80Mnemonics = map[string]bool{
	"LD": true, "ADD": true, "ADC": true, "SUB": true, "SBC": true,
	"AND": true, "OR": true, "XOR": true, "CP": true, "INC": true,
	"DEC": true, "JP": true, "JR": true, "CALL": true, "RET": true,
	"RETI": true, "RETN": true, "RST": true, "DJNZ": true, "PUSH": true,
	"POP": true, "EX": true, "EXX": true, "LDI": true, "LDIR": true,
	"LDD": true, "LDDR": true, "CPI": true, "CPIR": true, "CPD": true,
	"CPDR": true, "INI": true, "INIR": true, "IND": true, "INDR": true,
	"OUTI": true, "OTIR": true, "OUTD": true, "OTDR": true, "IN": true,
	"OUT": true, "RLCA": true, "RLA": true, "RRCA": true, "RRA": true,
	"RLC": true, "RL": true, "RRC": true, "RR": true, "SLA": true,
	"SRA": true, "SRL": true, "BIT": true, "SET": true, "RES": true,
	"DAA": true, "CPL": true, "NEG": true, "CCF": true, "SCF": true,
	"NOP": true, "HALT": true, "DI": true, "EI": true, "IM": true,
	"DB": true, "DW": true, "DS": true, "EQU": true,
}

func isZ80Mnemonic(word string) bool {
	upper := strings.ToUpper(word)
	if upper == "ORG" || upper == "INCLUDE" || upper == "ALIGN" ||
		upper == "PUBLIC" || upper == "EXTERN" {
		return true
	}
	return z80Mnemonics[upper]
}

func beautifyZ80Line(src []byte) []byte {
	s := strings.TrimRight(string(src), " \t")
	trimmed := strings.TrimLeft(s, " \t")
	if trimmed == "" || trimmed[0] == ';' {
		return []byte(s)
	}

	label := ""
	rest := trimmed

	splitIdx := -1
	for i := 0; i < len(trimmed); i++ {
		if trimmed[i] == ' ' || trimmed[i] == '\t' {
			splitIdx = i
			break
		}
	}

	if splitIdx > 0 {
		tok := trimmed[:splitIdx]
		after := strings.TrimLeft(trimmed[splitIdx:], " \t")
		if strings.HasSuffix(tok, ":") || !isZ80Mnemonic(tok) {
			label = tok
			rest = after
		}
	} else if strings.HasSuffix(trimmed, ":") {
		return []byte(trimmed)
	}

	var out strings.Builder
	if label != "" {
		out.WriteString(label)
		out.WriteByte('\t')
	} else {
		out.WriteByte('\t')
	}

	semicolonIdx := strings.IndexByte(rest, ';')
	var comment string
	instruction := rest
	if semicolonIdx >= 0 {
		instruction = strings.TrimRight(rest[:semicolonIdx], " \t")
		comment = rest[semicolonIdx:]
	}

	instrSplit := -1
	for i := 0; i < len(instruction); i++ {
		if instruction[i] == ' ' || instruction[i] == '\t' {
			instrSplit = i
			break
		}
	}

	if instrSplit > 0 {
		op := instruction[:instrSplit]
		operands := strings.TrimLeft(instruction[instrSplit:], " \t")
		out.WriteString(op)
		out.WriteByte('\t')
		out.WriteString(operands)
	} else if instruction != "" {
		out.WriteString(instruction)
	}

	if comment != "" {
		if out.Len() < 40 {
			out.WriteString(strings.Repeat(" ", 40-out.Len()))
		} else {
			out.WriteString("  ")
		}
		out.WriteString(comment)
	}

	return []byte(out.String())
}

func beautifyAssemblyBuffer() {
	cr, _ := getCurPos()
	packLine(cr)

	tot := getTotalLines()
	gBuf.mu.Lock()
	for r := 0; r < tot; r++ {
		orig := gBuf.lines[r]
		formatted := beautifyZ80Line(orig)
		gBuf.lines[r] = formatted
	}
	gBuf.fileModified = 1
	gBuf.mu.Unlock()

	unpackLine(cr)
	renderAllLines()
	modalNotifyStatus(
		"Beautifier Complete",
		"Assembly lines reformatted.",
	)
}
