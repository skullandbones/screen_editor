# Markdown Specification Demonstration Document

This document demonstrates CommonMark and GitHub Flavored Markdown (GFM)
syntax rendering across retro and modern environments.

---

## 1. Typography & Inline Formatting

Markdown provides versatile inline styling mechanisms:
- Standard text with **bold styling using double asterisks**.
- Alternative bold with __double underscores__.
- Subtle emphasis using *italic text with single asterisks*.
- Alternative emphasis with _single underscores_.
- Combined styling featuring ***bold and italic formatting***.
- Inline code spans such as `CALL_HOST_PRINT` and `KEY_CTRL_Q`.
- Documentation links like [Hardware Compatibility](docs/HARDWARE.TXT).

---

## 2. Headings Hierarchy

All six levels of ATX headings are supported:

### Level 3 Subheading
Paragraph content directly following a level 3 heading.

#### Level 4 Subheading
Detailed section content under a level 4 heading.

##### Level 5 Subheading
Fine-grained technical detail under a level 5 heading.

###### Level 6 Subheading
Deepest hierarchy level heading for specialized parameters.

---

## 3. Blockquotes

Blockquotes highlight quotations, notes, or contextual advisories:

> Antigravity Screen Editor (SE.COM) provides a distraction-free,
> full-screen editing experience across vintage CP/M-80 microcomputers
> and modern Linux workstations.
>
> All terminal surfaces adhere to strict ANSI/VT100 escape protocols.

---

## 4. Lists & Task Checklists

### Unordered Lists
* Asterisk bullet item representing primary system feature
* Secondary feature item with inline `code` identifier
  - Nested hyphen bullet item for secondary property
  - Additional nested property item
+ Plus sign bullet item representing complementary component

### Ordered Sequential Lists
1. Power on RomWBW RC2014 SBC hardware or launch software emulator.
2. Verify CP/M 2.2 console prompt is active on drive `C:`.
3. Launch screen editor with `se README.MD` transient command.
4. Press `Ctrl+P` followed by `3` to activate Markdown Viewer mode.
5. Review rendered document typography, tables, and code blocks.

### Task Checklists (GFM)
- [x] Complete CP/M 3 relocatable PRL module loader implementation.
- [x] Implement dynamic column width calculation for markdown tables.
- [x] Integrate canonical full-screen 22-line Help workspace layout.
- [x] Support direct Ctrl+Q exit sequence to host CP/M environment.
- [ ] Implement extended nested quote rendering pipeline.

---

## 5. Fenced Code Blocks

Fenced code blocks preserve preformatted indentation and whitespace:

```z80
; Z80 Routine: Send Character to Console
PUT_CHAR:
    LD C, 02H               ; BDOS console output function
    CALL 0005H              ; Invoke CP/M BDOS entry
    RET
```

```c
/* Standard C Demonstration */
int main(int argc, char **argv) {
    printf("Screen Editor Markdown Demo\n");
    return 0;
}
```

---

## 6. GitHub Flavored Markdown Tables

GFM tables render with aligned columns, headers, and separator rules:

| Command | Action | Scope | Description |
|---|---|---|---|
| Ctrl+O | Open File | Global | Launch canonical Tier 1 Open File screen |
| Ctrl+S | Save File | Global | Launch canonical Tier 1 Save File screen |
| Ctrl+K | Help Keys | Local | Full-screen Help workspace or block menu |
| Ctrl+P | Plugin UI | Context | Open context-aware plugin selection menu |
| Ctrl+Q | Quick Exit | Global | Exit editor cleanly to CP/M console |

### System Hardware Targets

| Platform | Processor | Bus Speed | Max TPA |
|---|---|---|---|
| RC2014 RomWBW | Z80 / Z180 | 7.37 MHz | 53.75 KB |
| Standard CP/M | Z80 | 4.00 MHz | 54.75 KB |
| Spectrum Next | Z80N | 28.0 MHz | 53.75 KB |
| SC131 Pocket | Z180 | 18.4 MHz | 53.75 KB |

---

## 7. Horizontal Rules

Three standard delimiter styles represent thematic page transitions:

Hyphens:
---

Asterisks:
***

Underscores:
___

End of Demonstration Document.
