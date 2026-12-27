// wordmap: when each word of a sound file is said, as one JSON object.
//
//   wordmap --language fr [--model transcriber|dictation] FILE.wav
//   wordmap --check        which languages can be heard on this machine, in this session?
//
// It is the speech recognition built into macOS 26 (Speech), which comes in two models that do
// not make the same mistakes: "transcriber", made for long recordings, and "dictation", the one
// behind the keyboard. Nothing leaves the machine and nothing is ever downloaded: when macOS does
// not already hold the model of the language, the tool says so and exits with 3.
//
// It only hears. Which time each word of the transcript is given is decided in
// app/pipeline/word_clock.py, where it is tested without a Mac.

import AVFoundation
import CoreMedia
import Foundation
import Speech

let models = ["transcriber", "dictation"]

/// Some text as macOS cuts it (a word, a part of one, or a few short ones) and when it is said.
struct Piece: Encodable {
    let text: String
    let start: Double
    let end: Double
}

struct Report: Encodable {
    let locale: String
    let model: String
    let pieces: [Piece]
}

func say(_ message: String) {
    FileHandle.standardError.write(Data("wordmap: \(message)\n".utf8))
}

func usage() -> Never {
    say("usage: wordmap --language CODE [--model \(models.joined(separator: "|"))] FILE.wav | --check")
    exit(2)
}

/// "fr" for "fr", "fr-FR" and "french": a transcription writes the language in any of these ways.
func languageCode(_ name: String) -> String {
    let english = Locale(identifier: "en_US")
    let named = Locale.LanguageCode.isoLanguageCodes.first {
        english.localizedString(forLanguageCode: $0.identifier)?.lowercased() == name.lowercased()
    }
    return named?.identifier ?? Locale(identifier: name).language.languageCode?.identifier ?? name
}

@available(macOS 26.0, *)
func installedLocales(_ model: String) async -> [Locale] {
    model == "dictation"
        ? await DictationTranscriber.installedLocales
        : SpeechTranscriber.isAvailable ? await SpeechTranscriber.installedLocales : []
}

/// The variety of the language most of its speakers use (fr_FR, en_US), else any installed one.
@available(macOS 26.0, *)
func installedLocale(_ language: String, _ model: String) async -> Locale? {
    let found = await installedLocales(model)
        .filter { $0.language.languageCode?.identifier == language }
        .sorted { $0.identifier < $1.identifier }
    let usual = Locale.Language(identifier: language).maximalIdentifier.split(separator: "-").last
    return found.first { $0.region?.identifier == usual.map(String.init) } ?? found.first
}

@available(macOS 26.0, *)
func pieces(_ text: AttributedString) -> [Piece] {
    text.runs.compactMap { run in
        guard let time = run.audioTimeRange else { return nil }
        let seconds = [time.start, time.end].map { ($0.seconds * 1000).rounded() / 1000 }
        guard seconds.allSatisfy(\.isFinite) else { return nil }
        return Piece(text: String(text[run.range].characters), start: seconds[0], end: seconds[1])
    }
}

@available(macOS 26.0, *)
func listen(to file: AVAudioFile, with module: any SpeechModule) async throws {
    let analyzer = SpeechAnalyzer(modules: [module])
    if let last = try await analyzer.analyzeSequence(from: file) {
        try await analyzer.finalizeAndFinish(through: last)
    } else {
        await analyzer.cancelAndFinishNow()
    }
}

@available(macOS 26.0, *)
func hear(_ file: AVAudioFile, _ locale: Locale, _ model: String) async throws -> [Piece] {
    if model == "dictation" {
        let module = DictationTranscriber(
            locale: locale, contentHints: [], transcriptionOptions: [.punctuation],
            reportingOptions: [], attributeOptions: [.audioTimeRange])
        async let heard = module.results.reduce(into: []) { $0 += pieces($1.text) }
        try await listen(to: file, with: module)
        return try await heard
    }
    let module = SpeechTranscriber(
        locale: locale, transcriptionOptions: [], reportingOptions: [],
        attributeOptions: [.audioTimeRange])
    async let heard = module.results.reduce(into: []) { $0 += pieces($1.text) }
    try await listen(to: file, with: module)
    return try await heard
}

/// What this machine can hear, for the build script, the worker and the doctor. macOS gives and
/// takes its models by itself: without any, the tool still works, and the worker does without it.
@available(macOS 26.0, *)
func check() async -> Never {
    var ways: [String: Int] = [:]
    for model in models {
        let languages = await installedLocales(model).compactMap { $0.language.languageCode?.identifier }
        for language in Set(languages) { ways[language, default: 0] += 1 }
    }
    let heard = ways.sorted { $0.key < $1.key }.map { "\($0.key) (\($0.value) of \(models.count) models)" }
    print("ok, hears \(heard.isEmpty ? "no language" : heard.joined(separator: ", "))")
    exit(0)
}

@available(macOS 26.0, *)
func report(_ path: String, _ language: String, _ model: String) async -> Never {
    guard let locale = await installedLocale(language, model) else {
        say("\(model): the model of \"\(language)\" is not installed on this Mac")
        exit(3)
    }
    do {
        let file = try AVAudioFile(forReading: URL(fileURLWithPath: path))
        let heard = try await hear(file, locale, model)
        let report = Report(locale: locale.identifier, model: model, pieces: heard)
        FileHandle.standardOutput.write(try JSONEncoder().encode(report))
        exit(0)
    } catch {
        say("\(model): \(error.localizedDescription)")
        exit(1)
    }
}

var arguments = Array(CommandLine.arguments.dropFirst())
let checking = arguments == ["--check"]
var language = "", model = models[0]
while arguments.count > 2 {
    switch arguments[0] {
    case "--language": language = languageCode(arguments[1])
    case "--model" where models.contains(arguments[1]): model = arguments[1]
    default: usage()
    }
    arguments.removeFirst(2)
}
guard checking || (arguments.count == 1 && !arguments[0].hasPrefix("--") && !language.isEmpty) else { usage() }
if #available(macOS 26.0, *) {
    if checking { await check() }
    await report(arguments[0], language, model)
}
say("needs macOS 26")
exit(1)
