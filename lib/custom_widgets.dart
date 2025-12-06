import 'package:flutter/material.dart';
import 'dart:math';

class RandomizedText extends StatelessWidget {
  final String text;
  final List<String> options;
  final Gradient gradient;
  final TextStyle? style;
  final TextAlign? textAlign;
  final TextDirection? textDirection;
  final bool? softWrap;
  final TextOverflow? overflow;
  final int? maxLines;
  final Locale? locale;
  final StrutStyle? strutStyle;
  final TextWidthBasis? textWidthBasis;
  final TextHeightBehavior? textHeightBehavior;
  final double? minimumSwitchTime;
  final double? maximumSwitchTime;
  final double? minimumSwitchBackTime;
  final double? maximumSwitchBackTime;

  const RandomizedText({
    super.key,
    required this.text,
    required this.options,
    required this.gradient,
    this.style,
    this.textAlign,
    this.textDirection,
    this.softWrap,
    this.overflow,
    this.maxLines,
    this.locale,
    this.strutStyle,
    this.textWidthBasis,
    this.textHeightBehavior,
    this.minimumSwitchTime = 1.0,
    this.maximumSwitchTime = 10.0,
    this.minimumSwitchBackTime = 0.25,
    this.maximumSwitchBackTime = 0.5,
  });

  @override
  Widget build(BuildContext context) {
    return AnimatedSwitcher(
      duration: Duration(
        milliseconds: ((Random().nextDouble() *
            (maximumSwitchTime! - minimumSwitchTime!) +
            minimumSwitchTime!)*1000).round(),
      ),
      reverseDuration: Duration(
        milliseconds: ((Random().nextDouble() *
            (maximumSwitchBackTime! - minimumSwitchBackTime!) +
            minimumSwitchBackTime!)*1000).round(),
      ),
      child: GradientText(
        text: options[Random().nextInt(options.length)],
        gradient: gradient,
        style: style,
        textAlign: textAlign,
        textDirection: textDirection,
        softWrap: softWrap,
        overflow: overflow,
        maxLines: maxLines,
        locale: locale,
        strutStyle: strutStyle,
        textWidthBasis: textWidthBasis,
        textHeightBehavior: textHeightBehavior,
      ),
    );
  }
}

class GradientText extends StatelessWidget {
  final String text;
  final Gradient gradient;
  final TextStyle? style;
  final TextAlign? textAlign;
  final TextDirection? textDirection;
  final bool? softWrap;
  final TextOverflow? overflow;
  final int? maxLines;
  final Locale? locale;
  final StrutStyle? strutStyle;
  final TextWidthBasis? textWidthBasis;
  final TextHeightBehavior? textHeightBehavior;

  const GradientText({
    super.key,
    required this.text,
    required this.gradient,
    this.style,
    this.textAlign,
    this.textDirection,
    this.softWrap,
    this.overflow,
    this.maxLines,
    this.locale,
    this.strutStyle,
    this.textWidthBasis,
    this.textHeightBehavior,
  });

  @override
  Widget build(BuildContext context) {
    return ShaderMask(
      blendMode: BlendMode.srcIn,
      shaderCallback: (bounds) => gradient.createShader(
        Rect.fromLTWH(0, 0, bounds.width, bounds.height),
      ),
      child: Text(
        text,
        style: style,
        textAlign: textAlign,
        textDirection: textDirection,
        softWrap: softWrap,
        overflow: overflow,
        maxLines: maxLines,
        locale: locale,
        strutStyle: strutStyle,
        textWidthBasis: textWidthBasis,
        textHeightBehavior: textHeightBehavior,
      ),
    );
  }
}