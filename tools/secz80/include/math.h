/*
 * math.h - ANSI C89 IEEE-754 Single-Precision Math Library for SECZ80
 * float and double are 32-bit IEEE-754 single precision; LIBFLOAT.LIB
 * is auto-linked whenever math or float routines are referenced.
 */
#ifndef _CZ80_MATH_H
#define _CZ80_MATH_H

#define M_PI     3.14159265f
#define M_PI_2   1.57079633f
#define M_PI_4   0.78539816f
#define M_2PI    6.28318531f
#define M_1_PI   0.31830989f
#define M_2_PI   0.63661977f
#define M_E      2.71828183f
#define M_LN2    0.69314718f
#define M_LN10   2.30258509f
#define M_LOG2E  1.44269504f
#define M_LOG10E 0.43429448f
#define M_SQRT2  1.41421356f

double fabs(double x);
double sqrt(double x);
double floor(double x);
double ceil(double x);
double fmod(double x, double y);
double ldexp(double x, int n);
double sin(double x);
double cos(double x);
double tan(double x);
double atan(double x);
double atan2(double y, double x);
double exp(double x);
double log(double x);
double log10(double x);
double pow(double x, double y);

#endif
