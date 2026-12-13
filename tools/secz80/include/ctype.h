/*
 * ctype.h - ASCII Character Classification & Case Conversion for SECZ80
 */
#ifndef _CZ80_CTYPE_H
#define _CZ80_CTYPE_H

int __fastcall isalnum(int c);
int __fastcall isalpha(int c);
int __fastcall iscntrl(int c);
int __fastcall isdigit(int c);
int __fastcall isgraph(int c);
int __fastcall islower(int c);
int __fastcall isprint(int c);
int __fastcall ispunct(int c);
int __fastcall isspace(int c);
int __fastcall isupper(int c);
int __fastcall isxdigit(int c);
int __fastcall tolower(int c);
int __fastcall toupper(int c);

#endif
