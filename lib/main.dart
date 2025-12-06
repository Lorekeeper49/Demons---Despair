import 'package:dnd/custom_widgets.dart';
import 'package:flutter/material.dart';
import 'constants.dart';

void main() {
  runApp(const DnD());
}

class DnD extends StatelessWidget {
  const DnD({super.key});

  // This widget is the root of your application.
  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: gameTitle,
      theme: ThemeData(
        // This is the theme of your application.
        //
        // TRY THIS: Try running your application with "flutter run". You'll see
        // the application has a purple toolbar. Then, without quitting the app,
        // try changing the seedColor in the colorScheme below to Colors.green
        // and then invoke "hot reload" (save your changes or press the "hot
        // reload" button in a Flutter-supported IDE, or press "r" if you used
        // the command line to start the app).
        //
        // Notice that the counter didn't reset back to zero; the application
        // state is not lost during the reload. To reset the state, use hot
        // restart instead.
        //
        // This works for code too, not just values: Most code changes can be
        // tested with just a hot reload.
        colorScheme: .fromSeed(seedColor: Colors.black),
      ),
      home: TitleScreen(),
    );
  }
}

class TitleScreen extends StatefulWidget {
  const TitleScreen({super.key});

  // This widget is the home page of your application. It is stateful, meaning
  // that it has a State object (defined below) that contains fields that affect
  // how it looks.

  // This class is the configuration for the state. It holds the values (in this
  // case the title) provided by the parent (in this case the App widget) and
  // used by the build method of the State. Fields in a Widget subclass are
  // always marked "final".

  @override
  State<TitleScreen> createState() => _TitleScreenState();
}

class _TitleScreenState extends State<TitleScreen> {

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Stack(
        children: [
          Center(
            child: Column(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                const RandomizedText(text: "Demons", options: titleWords, gradient: LinearGradient(colors: [Colors.black, Colors.red], begin: Alignment.topCenter, end: Alignment.bottomCenter), style: TextStyle(fontSize: 100), textAlign: TextAlign.center),
                const Text("&", style: TextStyle(fontSize: 25, color: Colors.red, fontWeight: FontWeight.bold), textAlign: TextAlign.center),
                const RandomizedText(text: "Despair", options: titleWords, gradient: LinearGradient(colors: [Colors.red, Colors.black], begin: Alignment.topCenter, end: Alignment.bottomCenter), style: TextStyle(fontSize: 100), textAlign: TextAlign.center),
                const Text("A Tabletop RPG online interface."),
                const SizedBox(height: 40),
                Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    ElevatedButton(
                      onPressed: () {
                        // Navigate to first screen
                      },
                      child: const Text('Host as Game Master'),
                    ),
                    const SizedBox(width: 20),
                    ElevatedButton(
                      onPressed: () {
                        // Navigate to second screen
                      },
                      child: const Text('Join as Game Player'),
                    ),
                  ],
                ),
              ],
            ),
          ),
          Positioned(
            top: 20,
            right: 20,
            child: DropdownButton<String>(
              value: 'English',
              items: <String>['English', '中文', '日本語', 'Español']
                  .map((String value) {
                return DropdownMenuItem<String>(
                  value: value,
                  child: Text(value),
                );
              }).toList(),
              onChanged: (String? newValue) {
                setState(() {
                  // Do something with the selected language
                });
              },
            ),
          ),
        ],
      ),
    );

  }
}
