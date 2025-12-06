import 'package:flutter/material.dart';
import 'dart:math';
import 'dart:async';

class RandomizedText extends StatefulWidget {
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
    this.minimumSwitchTime = 0,
    this.maximumSwitchTime = 1.5,
    this.minimumSwitchBackTime = 0,
    this.maximumSwitchBackTime = 0.15,
  });

  @override
  State<RandomizedText> createState() => _RandomizedTextState();
}

class _RandomizedTextState extends State<RandomizedText> {
  late String _currentText;
  Timer? _timer;
  final Random _random = Random();
  bool _isShowingRandom = false;

  @override
  void initState() {
    super.initState();
    _currentText = widget.text;
    _scheduleSwitch();
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  void _scheduleSwitch() {
    _timer?.cancel();
    
    final duration = _isShowingRandom
        ? _getRandomDuration(
            widget.minimumSwitchBackTime!,
            widget.maximumSwitchBackTime!,
          )
        : _getRandomDuration(
            widget.minimumSwitchTime!,
            widget.maximumSwitchTime!,
          );

    _timer = Timer(duration, () {
      if (_isShowingRandom) {
        // Switch back to default text
        setState(() {
          _currentText = widget.text;
          _isShowingRandom = false;
        });
      } else {
        // Switch to random option
        setState(() {
          _currentText = widget.options[_random.nextInt(widget.options.length)];
          _isShowingRandom = true;
        });
      }
      _scheduleSwitch(); // Schedule next switch
    });
  }

  Duration _getRandomDuration(double min, double max) {
    final seconds = _random.nextDouble() * (max - min) + min;
    return Duration(milliseconds: (seconds * 1000).round());
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedSwitcher(
      duration: const Duration(),
      child: GradientText(
        key: ValueKey(_currentText),
        text: _currentText,
        gradient: widget.gradient,
        style: widget.style,
        textAlign: widget.textAlign,
        textDirection: widget.textDirection,
        softWrap: widget.softWrap,
        overflow: widget.overflow,
        maxLines: widget.maxLines,
        locale: widget.locale,
        strutStyle: widget.strutStyle,
        textWidthBasis: widget.textWidthBasis,
        textHeightBehavior: widget.textHeightBehavior,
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