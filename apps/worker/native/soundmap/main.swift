// soundmap: how much a sound file laughs, talks, plays music..., over time, as one JSON object.
//
//   soundmap [--window 1] [--overlap 0.5] FILE.wav
//   soundmap --check       is the sound classifier usable on this machine, in this session?
//
// It is the classifier built into macOS (SoundAnalysis): nothing is downloaded, nothing leaves
// the machine. It only measures: what counts as a laugh worth showing, and where it really starts,
// are decided in app/pipeline/sound_marks.py, where they are tested without a Mac.

import CoreMedia
import Foundation
import SoundAnalysis

// One value per family: the most likely of its classes.
let families: [(name: String, classes: [String])] = [
    ("laugh", ["laughter", "giggling", "chuckle_chortle", "belly_laugh", "snicker"]),
    ("shout", ["shout", "yell", "screaming"]),
    ("cry", ["crying_sobbing"]),
    ("applause", ["applause", "clapping", "cheering"]),
    ("speech", ["speech"]),
    ("music", ["music"]),
]

struct Report: Encodable {
    let window: Double          // seconds each value looks at
    let starts: [Double]        // where each window starts, in seconds
    let values: [String: [Double]]
}

final class Sink: NSObject, SNResultsObserving {
    var starts: [Double] = []
    var values: [String: [Double]] = [:]
    var failure: Error?

    func request(_ request: SNRequest, didProduce result: SNResult) {
        guard let result = result as? SNClassificationResult else { return }
        starts.append((result.timeRange.start.seconds * 100).rounded() / 100)
        for family in families {
            let best = family.classes.compactMap { result.classification(forIdentifier: $0)?.confidence }.max()
            values[family.name, default: []].append(((best ?? 0) * 1000).rounded() / 1000)
        }
    }

    func request(_ request: SNRequest, didFailWithError error: Error) { failure = error }
}

func usage() -> Never {
    FileHandle.standardError.write(
        Data("usage: soundmap [--window SECONDS] [--overlap SHARE] FILE.wav | --check\n".utf8))
    exit(2)
}

do {
    var arguments = Array(CommandLine.arguments.dropFirst())
    let request = try SNClassifySoundRequest(classifierIdentifier: .version1)
    if arguments == ["--check"] {
        print("ok, \(request.knownClassifications.count) sounds known")
        exit(0)
    }
    var window = 1.0
    var overlap = 0.5
    while arguments.count > 2, let value = Double(arguments[1]) {
        switch arguments[0] {
        case "--window": window = value
        case "--overlap": overlap = value
        default: usage()
        }
        arguments.removeFirst(2)
    }
    guard arguments.count == 1, let path = arguments.first, !path.hasPrefix("--"),
          (0.5...15).contains(window), (0..<1).contains(overlap) else { usage() }
    request.windowDuration = CMTimeMakeWithSeconds(window, preferredTimescale: 48_000)
    request.overlapFactor = overlap
    let analyzer = try SNAudioFileAnalyzer(url: URL(fileURLWithPath: path))
    let sink = Sink()
    try analyzer.add(request, withObserver: sink)
    analyzer.analyze()
    if let failure = sink.failure { throw failure }
    let report = Report(window: window, starts: sink.starts, values: sink.values)
    FileHandle.standardOutput.write(try JSONEncoder().encode(report))
} catch {
    FileHandle.standardError.write(Data("soundmap: \(error.localizedDescription)\n".utf8))
    exit(1)
}
