// facemap: where the faces are in chosen windows of a video, as one JSON object.
//
//   facemap [--fps 6] [--ffmpeg PATH] [--decoder auto|avfoundation|ffmpeg]
//           [--width 1280] [--hands] [--text SECONDS] [--tones SECONDS] [--heads SECONDS]
//           --window START_MS:END_MS [--window START_MS:END_MS ...] VIDEO
//   facemap --check        is Vision usable on this machine, in this session?
//
// --width    pictures are looked at this wide at most: more for faces far from the camera
// --hands    also where the hands are (a gesture, a hand on a face)
// --text     also the writing in the picture, a moment after each change, then less and less
//            often, every SECONDS at least
// --tones    also the colours of the whole picture, at each change and every SECONDS: which
//            camera this is
// --heads    also where each head ends, hair and hat included, and the colours of the
//            person, as often
//
// It only measures. Which face matters, what counts as a cut and where the crop
// goes are decided in app/pipeline/face_map.py, where they are tested without a Mac.
//
// Every number about a place is a share of the displayed frame (rotation applied),
// origin top left. Every time is in ms from the start of the video, read off the
// frame itself: the crop has to change on the exact frame where the source does.

import AVFoundation
import Accelerate
import CoreVideo
import Foundation
import Vision

// Detection runs on pictures of at most this width: Vision scales them down anyway,
// and a 1080p or 4K source would only cost more to move around.
// Set once by --width, before any picture is read.
nonisolated(unsafe) var maxPictureWidth = 1280
// Pictures waiting for Vision. More only holds memory: the neural engine takes them in turn.
let detectionsInFlight = 4
// Between two pictures looked at, the ones kept to see what moves in a face, and the
// time between them: the speech of the lips, not the noise of a 60 Hz source.
let trailLength = 6, trailStep = 0.03

struct Failure: Error, CustomStringConvertible {
    let description: String
    init(_ description: String) { self.description = description }
}

struct Window {
    let start: Double
    let end: Double
}

// MARK: - Output

struct Face: Encodable {
    let box: [Double]        // x, y, width, height
    let eyes: [[Double]]     // both eyes, left one of the picture first; empty when unknown
    let mouth: Double?       // opening of the lips, as a share of the height of the face
    let yaw: Double?         // radians: 0 faces the camera, about 1.5 is a profile
    let confidence: Double
    // When there are several faces: how much the mouth, then the eyes and the forehead,
    // change from one frame to the next, out of 255. Small or turned lips are not
    // measured well; that they move still shows.
    var stir: [Double]?
    let roll: Double?        // radians: the head leans to a shoulder
    let pitch: Double?       // radians: the head nods
    let marks: Marks?
    // How fine the detail of the face is: mean change of brightness (0 to 255) from a
    // pixel to its neighbours, then to pixels twice as far. A soft face loses the first.
    var detail: [Double]?
    var light: Double?       // mean brightness of the face, 0 to 255
    // Only on the pictures --heads chose. The left, the top and the right of the whole
    // head: a face box stops in the middle of the forehead, the outline of the person does
    // not. Then the colours (brightness and two colour signals, 0 to 255) of the hair, of
    // the skin and of the clothes, empty where they are out of the picture: they tell two
    // people of the same video apart, and nothing more.
    var head: [Double]?
    var colours: [[Double]]?
}

/// The points of a face that an expression moves. Places like everything else; pairs
/// have the left one of the picture first.
struct Marks: Encodable {
    let brows: [[Double]]    // the middle of each eyebrow
    let lids: [Double]       // how open each eye is, as a share of the height of the face
    let pupils: [[Double]]
    let lips: [[Double]]     // both corners of the mouth, then its top and its bottom
    let chin: [Double]       // the lowest point of the contour of the face
    let nose: [Double]
}

struct Hand: Encodable {
    let box: [Double]        // around the joints that are seen
    let confidence: Double
}

struct Writing: Encodable {
    let box: [Double]
    let string: String
    let confidence: Double
}

struct Sample: Encodable {
    let ms: Double
    let faces: [Face]
    var hands: [Hand]?       // only with --hands
    var text: [Writing]?     // only on the pictures --text chose
    var tones: [Double]?     // only on the pictures --tones chose
    var light: Double?       // mean brightness of the picture, 0 to 255
    var detail: [Double]?    // as for a face, on the whole picture
}

/// What else to look for in a picture, next to its faces.
struct Wanted {
    var hands = false
    var text = false
    var tones = false
    var heads = false
}

/// A frame that does not look like the one before it.
struct Change: Encodable {
    let ms: Double           // the first frame of the new picture
    let before_ms: Double    // the last frame of the old one
    let amount: Double       // mean difference of brightness, out of 255
    let usual: Double        // what neighbouring frames differ by
}

/// A picture that dissolves into another one, or into black, over several frames.
struct Melt: Encodable {
    let ms: Double           // the frame halfway
    let start_ms: Double     // the last frame of the first picture alone
    let end_ms: Double       // the first frame of the second one alone
    let amount: Double       // mean difference of brightness between both pictures, out of 255
}

struct WindowReport: Encodable {
    let start_ms: Double
    let end_ms: Double
    let frames: [Sample]
    let changes: [Change]
    let melts: [Melt]
    let voice: [[Double]]    // one row per step of VoiceMeter, empty without sound
}

struct Report: Encodable {
    let version = 4
    let voice_step_ms = VoiceMeter.stepSeconds * 1000
    let decoder: String
    let width: Int
    let height: Int
    let unread: Int          // pictures macOS gave up reading
    let windows: [WindowReport]
}

func rounded(_ value: Double, _ digits: Double = 10_000) -> Double { (value * digits).rounded() / digits }

func milliseconds(_ seconds: Double) -> Double { rounded(seconds * 1000, 1000) }

// MARK: - Pictures

struct Picture {
    let time: Double
    let pixels: CVPixelBuffer
}

protocol PictureSource {
    var name: String { get }
    var orientation: CGImagePropertyOrientation { get }
    /// Every frame of the window, in order. Throws when the file cannot be read this way.
    func read(_ window: Window, _ body: (Picture) throws -> Void) throws
}

/// Hardware decoding, for what the machine knows how to decode (H.264, HEVC, sometimes AV1).
final class AssetSource: PictureSource {
    let name = "avfoundation"
    let orientation: CGImagePropertyOrientation
    private let asset: AVURLAsset
    private let track: AVAssetTrack
    private let settings: [String: Any]

    init(path: String) async throws {
        asset = AVURLAsset(url: URL(fileURLWithPath: path))
        guard let track = try await asset.loadTracks(withMediaType: .video).first else {
            throw Failure("no video track")
        }
        guard try await track.load(.isDecodable) else { throw Failure("no decoder for this format") }
        self.track = track
        let (size, transform) = try await track.load(.naturalSize, .preferredTransform)
        guard let orientation = Self.orientation(of: transform) else {
            throw Failure("the picture is neither upright nor turned by a quarter")
        }
        self.orientation = orientation
        var settings: [String: Any] = [
            kCVPixelBufferPixelFormatTypeKey as String:
                kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange
        ]
        let shrink = Double(maxPictureWidth) / max(size.width, size.height)
        if shrink < 1 {
            settings[kCVPixelBufferWidthKey as String] = Int(size.width * shrink / 2) * 2
            settings[kCVPixelBufferHeightKey as String] = Int(size.height * shrink / 2) * 2
        }
        self.settings = settings
    }

    private static func orientation(of t: CGAffineTransform) -> CGImagePropertyOrientation? {
        switch (t.a.rounded(), t.b.rounded(), t.c.rounded(), t.d.rounded()) {
        case (1, 0, 0, 1): return .up
        case (0, 1, -1, 0): return .right
        case (-1, 0, 0, -1): return .down
        case (0, -1, 1, 0): return .left
        default: return nil
        }
    }

    func read(_ window: Window, _ body: (Picture) throws -> Void) throws {
        let reader = try AVAssetReader(asset: asset)
        reader.timeRange = CMTimeRange(
            start: CMTime(seconds: window.start, preferredTimescale: 90_000),
            end: CMTime(seconds: window.end, preferredTimescale: 90_000)
        )
        let output = AVAssetReaderTrackOutput(track: track, outputSettings: settings)
        output.alwaysCopiesSampleData = false
        guard reader.canAdd(output) else { throw Failure("no reader for this format") }
        reader.add(output)
        guard reader.startReading() else { throw Failure("cannot read: \(reason(reader.error))") }
        defer { reader.cancelReading() }
        while let sample = output.copyNextSampleBuffer() {
            guard let pixels = CMSampleBufferGetImageBuffer(sample) else { continue }
            try body(Picture(time: sample.presentationTimeStamp.seconds, pixels: pixels))
        }
        if reader.status == .failed { throw Failure("cannot decode: \(reason(reader.error))") }
    }
}

/// Raw frames piped from ffmpeg, for the formats Apple's decoders refuse on this machine.
final class PipedSource: PictureSource {
    let name = "ffmpeg"
    let orientation = CGImagePropertyOrientation.up  // ffmpeg turns the picture itself
    private let path: String
    private let ffmpeg: String
    private var pool: CVPixelBufferPool?
    private var poolSize = (width: 0, height: 0)

    init(path: String, ffmpeg: String) {
        self.path = path
        self.ffmpeg = ffmpeg
    }

    func read(_ window: Window, _ body: (Picture) throws -> Void) throws {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        process.arguments = [
            ffmpeg, "-hide_banner", "-nostats", "-nostdin", "-loglevel", "info",
            "-ss", String(format: "%.3f", window.start),
            "-t", String(format: "%.3f", window.end - window.start),
            "-i", path, "-map", "0:v:0", "-an", "-sn", "-dn",
            // showinfo is what tells the time of each frame: a raw stream has none.
            "-vf", "scale='min(\(maxPictureWidth),iw)':-2:flags=fast_bilinear,"
                + "format=nv12,showinfo=checksum=0",
            "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "nv12", "pipe:1",
        ]
        let frames = Pipe(), notes = Pipe()
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = frames
        process.standardError = notes
        let log = FrameLog(notes.fileHandleForReading)
        do { try process.run() } catch { throw Failure("cannot start ffmpeg: \(reason(error))") }
        defer {
            if process.isRunning { process.terminate() }
            process.waitUntilExit()
        }
        log.start()
        let input = frames.fileHandleForReading.fileDescriptor
        while let note = log.next() {
            let pixels = try buffer(width: note.width, height: note.height)
            guard fill(pixels, from: input) else { throw Failure("ffmpeg stopped inside a frame") }
            try body(Picture(time: window.start + note.time, pixels: pixels))
        }
        process.waitUntilExit()
        guard process.terminationStatus == 0 else {
            throw Failure("ffmpeg failed: \(log.lastLine)")
        }
    }

    private func buffer(width: Int, height: Int) throws -> CVPixelBuffer {
        if pool == nil || poolSize != (width, height) {
            let attributes: [String: Any] = [
                kCVPixelBufferPixelFormatTypeKey as String:
                    kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
                kCVPixelBufferWidthKey as String: width,
                kCVPixelBufferHeightKey as String: height,
                kCVPixelBufferIOSurfacePropertiesKey as String: [String: Any](),
            ]
            CVPixelBufferPoolCreate(nil, nil, attributes as CFDictionary, &pool)
            poolSize = (width, height)
        }
        var pixels: CVPixelBuffer?
        guard let pool, CVPixelBufferPoolCreatePixelBuffer(nil, pool, &pixels) == kCVReturnSuccess,
              let pixels
        else { throw Failure("no memory for a picture") }
        return pixels
    }

    private func fill(_ pixels: CVPixelBuffer, from input: Int32) -> Bool {
        CVPixelBufferLockBaseAddress(pixels, [])
        defer { CVPixelBufferUnlockBaseAddress(pixels, []) }
        let width = CVPixelBufferGetWidth(pixels)
        for plane in 0..<2 {
            guard let base = CVPixelBufferGetBaseAddressOfPlane(pixels, plane) else { return false }
            let stride = CVPixelBufferGetBytesPerRowOfPlane(pixels, plane)
            let rows = CVPixelBufferGetHeightOfPlane(pixels, plane)
            if stride == width {
                guard readFully(input, base, rows * width) == rows * width else { return false }
            } else {
                for row in 0..<rows {
                    guard readFully(input, base + row * stride, width) == width else { return false }
                }
            }
        }
        return true
    }
}

/// How many bytes were read: fewer than ``count`` only at the end of the pipe.
func readFully(_ input: Int32, _ base: UnsafeMutableRawPointer, _ count: Int) -> Int {
    var done = 0
    while done < count {
        let got = Darwin.read(input, base + done, count - done)
        if got < 0 && errno == EINTR { continue }
        if got <= 0 { break }
        done += got
    }
    return done
}

/// The time and the size of each frame ffmpeg is about to write, read off its log.
final class FrameLog: @unchecked Sendable {
    struct Note {
        let time: Double
        let width: Int
        let height: Int
    }

    private let handle: FileHandle
    private let condition = NSCondition()
    private var notes: [Note] = []
    private var ended = false
    private var last = ""

    init(_ handle: FileHandle) { self.handle = handle }

    var lastLine: String {
        condition.lock()
        defer { condition.unlock() }
        return last
    }

    func start() {
        Thread.detachNewThread { [self] in
            var pending = Data(), more = true
            while more {
                // A thread has no pool of its own: without this one, every chunk would stay in
                // memory until the end, 20 KB for each picture of the video.
                more = autoreleasepool {
                    let chunk = handle.availableData
                    pending.append(chunk)
                    while let end = pending.firstIndex(of: 0x0A) {
                        take(String(decoding: pending[pending.startIndex..<end], as: UTF8.self))
                        pending.removeSubrange(pending.startIndex...end)
                    }
                    return !chunk.isEmpty
                }
            }
            condition.lock()
            ended = true
            condition.broadcast()
            condition.unlock()
        }
    }

    /// Waits for the next frame; nil once ffmpeg has none left.
    func next() -> Note? {
        condition.lock()
        defer { condition.unlock() }
        while notes.isEmpty && !ended { condition.wait() }
        return notes.isEmpty ? nil : notes.removeFirst()
    }

    private func take(_ line: String) {
        condition.lock()
        defer { condition.unlock() }
        guard line.contains("showinfo"), let time = value("pts_time:", in: line).flatMap(Double.init),
              let size = value(" s:", in: line)?.split(separator: "x").compactMap({ Int($0) }),
              size.count == 2
        else {
            if !line.isEmpty && !line.contains("showinfo") { last = line }
            return
        }
        notes.append(Note(time: time, width: size[0], height: size[1]))
        condition.signal()
    }

    private func value(_ key: String, in line: String) -> String? {
        guard let found = line.range(of: key) else { return nil }
        return line[found.upperBound...].drop(while: { $0 == " " })
            .prefix(while: { $0 != " " }).description
    }
}

// MARK: - Cuts of the source

/// A frame reduced to the brightness of a grid of cells: enough to see a cut, blind to
/// grain and to small moves.
struct Thumbprint {
    static let columns = 32, rows = 18
    let cells: [Float]

    init(_ pixels: CVPixelBuffer) {
        CVPixelBufferLockBaseAddress(pixels, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(pixels, .readOnly) }
        var cells = [Float](repeating: 0, count: Self.columns * Self.rows)
        if let base = CVPixelBufferGetBaseAddressOfPlane(pixels, 0) {
            let luma = base.assumingMemoryBound(to: UInt8.self)
            let stride = CVPixelBufferGetBytesPerRowOfPlane(pixels, 0)
            let width = CVPixelBufferGetWidth(pixels), height = CVPixelBufferGetHeight(pixels)
            for row in 0..<Self.rows {
                for column in 0..<Self.columns {
                    var sum = 0, count = 0
                    var y = row * height / Self.rows
                    while y < (row + 1) * height / Self.rows {
                        var x = column * width / Self.columns
                        while x < (column + 1) * width / Self.columns {
                            sum += Int(luma[y * stride + x])
                            count += 1
                            x += 4
                        }
                        y += 4
                    }
                    cells[row * Self.columns + column] = Float(sum) / Float(max(1, count))
                }
            }
        }
        self.cells = cells
    }

    func distance(to other: Thumbprint) -> Double {
        var sum: Float = 0
        for (a, b) in zip(cells, other.cells) { sum += abs(a - b) }
        return Double(sum) / Double(cells.count)
    }

    var light: Double { rounded(Double(cells.reduce(0, +)) / Double(cells.count), 10) }

    /// The picture as a few numbers that two shots of the same camera share: its
    /// brightness on a grid of 16 x 9, then its two colour signals on a grid of 4 x 3.
    func tones(_ pixels: CVPixelBuffer) -> [Double] {
        var tones: [Double] = []
        for row in stride(from: 0, to: Self.rows, by: 2) {
            for column in stride(from: 0, to: Self.columns, by: 2) {
                let at = row * Self.columns + column
                let sum = cells[at] + cells[at + 1] + cells[at + Self.columns] + cells[at + Self.columns + 1]
                tones.append(Double((sum / 4).rounded()))
            }
        }
        CVPixelBufferLockBaseAddress(pixels, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(pixels, .readOnly) }
        guard CVPixelBufferGetPlaneCount(pixels) > 1,
              let base = CVPixelBufferGetBaseAddressOfPlane(pixels, 1)
        else { return tones }
        let chroma = base.assumingMemoryBound(to: UInt8.self)
        let rowBytes = CVPixelBufferGetBytesPerRowOfPlane(pixels, 1)
        let width = CVPixelBufferGetWidthOfPlane(pixels, 1), height = CVPixelBufferGetHeightOfPlane(pixels, 1)
        for signal in 0..<2 {
            for row in 0..<3 {
                for column in 0..<4 {
                    var sum = 0, count = 0
                    var y = row * height / 3
                    while y < (row + 1) * height / 3 {
                        var x = column * width / 4
                        while x < (column + 1) * width / 4 {
                            sum += Int(chroma[y * rowBytes + 2 * x + signal])
                            count += 1
                            x += 4
                        }
                        y += 4
                    }
                    tones.append((Double(sum) / Double(max(1, count))).rounded())
                }
            }
        }
        return tones
    }
}

/// How fine the detail is inside a box of the picture (see ``Face.detail``), and how
/// bright it is. Nil when the box holds no pixel.
func detail(of pixels: CVPixelBuffer, in box: [Double]) -> (detail: [Double], light: Double)? {
    CVPixelBufferLockBaseAddress(pixels, .readOnly)
    defer { CVPixelBufferUnlockBaseAddress(pixels, .readOnly) }
    guard let base = CVPixelBufferGetBaseAddressOfPlane(pixels, 0) else { return nil }
    let luma = base.assumingMemoryBound(to: UInt8.self)
    let stride = CVPixelBufferGetBytesPerRowOfPlane(pixels, 0)
    let width = CVPixelBufferGetWidth(pixels), height = CVPixelBufferGetHeight(pixels)
    let left = max(2, Int(box[0] * Double(width)))
    let right = min(width - 3, Int((box[0] + box[2]) * Double(width)))
    let top = max(2, Int(box[1] * Double(height)))
    let bottom = min(height - 3, Int((box[1] + box[3]) * Double(height)))
    guard right > left, bottom > top else { return nil }
    let step = max(1, min(right - left, bottom - top) / 96)
    var near = 0, far = 0, sum = 0, count = 0
    var y = top
    while y <= bottom {
        let row = luma + y * stride
        var x = left
        while x <= right {
            let here = Int(row[x])
            near += abs(4 * here - Int(row[x - 1]) - Int(row[x + 1])
                - Int(row[x - stride]) - Int(row[x + stride]))
            far += abs(4 * here - Int(row[x - 2]) - Int(row[x + 2])
                - Int(row[x - 2 * stride]) - Int(row[x + 2 * stride]))
            sum += here
            count += 1
            x += step
        }
        y += step
    }
    let pixelsSeen = Double(count)
    return ([rounded(Double(near) / pixelsSeen / 4, 100), rounded(Double(far) / pixelsSeen / 4, 100)],
            rounded(Double(sum) / pixelsSeen, 10))
}

/// Where a head ends: from its face, up and to both sides for as long as the outline of the
/// people lasts, down to the mouth. Nil when the face is not on anybody.
func head(of box: [Double], in people: CVPixelBuffer) -> [Double]? {
    CVPixelBufferLockBaseAddress(people, .readOnly)
    defer { CVPixelBufferUnlockBaseAddress(people, .readOnly) }
    guard let base = CVPixelBufferGetBaseAddress(people) else { return nil }
    let mask = base.assumingMemoryBound(to: UInt8.self)
    let stride = CVPixelBufferGetBytesPerRow(people)
    let width = CVPixelBufferGetWidth(people), height = CVPixelBufferGetHeight(people)
    func column(_ x: Double) -> Int { min(width - 1, max(0, Int(x * Double(width)))) }
    func row(_ y: Double) -> Int { min(height - 1, max(0, Int(y * Double(height)))) }
    func inside(_ x: Int, _ y: Int) -> Bool { mask[y * stride + x] > 127 }
    let (x, y, w, h) = (box[0], box[1], box[2], box[3])
    // Somebody may stand behind: a head is never this much larger than its face.
    let highest = row(y - 1.2 * h), first = column(x - w), last = column(x + 2 * w)
    let middle = column(x + w / 2), brow = row(y + 0.15 * h)
    guard inside(middle, brow) else { return nil }
    var top = brow
    for column in column(x + 0.2 * w)...column(x + 0.8 * w) where inside(column, brow) {
        var y = brow
        while y > highest && inside(column, y - 1) { y -= 1 }
        top = min(top, y)
    }
    var left = middle, right = middle
    for y in top...max(top, row(y + 0.75 * h)) where inside(middle, y) {
        var x = middle
        while x > first && inside(x - 1, y) { x -= 1 }
        left = min(left, x)
        x = middle
        while x < last && inside(x + 1, y) { x += 1 }
        right = max(right, x)
    }
    return [rounded(Double(left) / Double(width)), rounded(Double(top) / Double(height)),
            rounded(Double(right + 1) / Double(width))]
}

/// The mean colours of the hair, of the skin and of the clothes of somebody, taken inside
/// the outline of the people only.
func colours(
    of box: [Double], under crown: Double, in people: CVPixelBuffer, _ pixels: CVPixelBuffer
) -> [[Double]] {
    CVPixelBufferLockBaseAddress(people, .readOnly)
    CVPixelBufferLockBaseAddress(pixels, .readOnly)
    defer {
        CVPixelBufferUnlockBaseAddress(pixels, .readOnly)
        CVPixelBufferUnlockBaseAddress(people, .readOnly)
    }
    guard CVPixelBufferGetPlaneCount(pixels) > 1,
          let outline = CVPixelBufferGetBaseAddress(people)?.assumingMemoryBound(to: UInt8.self),
          let luma = CVPixelBufferGetBaseAddressOfPlane(pixels, 0)?.assumingMemoryBound(to: UInt8.self),
          let chroma = CVPixelBufferGetBaseAddressOfPlane(pixels, 1)?.assumingMemoryBound(to: UInt8.self)
    else { return [] }
    let outlineRow = CVPixelBufferGetBytesPerRow(people)
    let lumaRow = CVPixelBufferGetBytesPerRowOfPlane(pixels, 0)
    let chromaRow = CVPixelBufferGetBytesPerRowOfPlane(pixels, 1)
    let across = Double(CVPixelBufferGetWidth(people)), down = Double(CVPixelBufferGetHeight(people))
    let width = Double(CVPixelBufferGetWidth(pixels)), height = Double(CVPixelBufferGetHeight(pixels))
    let (x, y, w, h) = (box[0], box[1], box[2], box[3])
    func mean(_ left: Double, _ top: Double, _ right: Double, _ bottom: Double) -> [Double] {
        let steps = 24
        var sum = (0, 0, 0), count = 0
        for i in 0..<steps {
            for j in 0..<steps {
                let u = left + (right - left) * (Double(j) + 0.5) / Double(steps)
                let v = top + (bottom - top) * (Double(i) + 0.5) / Double(steps)
                guard u > 0, u < 1, v > 0, v < 1,
                      outline[Int(v * down) * outlineRow + Int(u * across)] > 200 else { continue }
                let px = Int(u * width), py = Int(v * height)
                let at = (py / 2) * chromaRow + (px / 2) * 2
                sum.0 += Int(luma[py * lumaRow + px])
                sum.1 += Int(chroma[at])
                sum.2 += Int(chroma[at + 1])
                count += 1
            }
        }
        guard count >= steps * steps / 5 else { return [] }
        return [sum.0, sum.1, sum.2].map { rounded(Double($0) / Double(count), 10) }
    }
    return [mean(x + 0.15 * w, crown, x + 0.85 * w, max(crown + 0.1 * h, y - 0.1 * h)),
            mean(x + 0.3 * w, y + 0.4 * h, x + 0.7 * w, y + 0.7 * h),
            mean(x - 0.3 * w, y + 1.4 * h, x + 1.3 * w, y + 2.4 * h)]
}

/// Spots the frames that break with the ones around them.
struct ChangeSeries {
    // Below this, two pictures of the same shot; and how far above its neighbours a
    // change must stand. Both are loose on purpose: the caller has the last word.
    static let smallest = 2.0, standsOut = 3.0
    static let reach = 8  // neighbours looked at on each side

    private(set) var times: [Double] = []
    private(set) var amounts: [Double] = []

    mutating func append(time: Double, amount: Double) {
        times.append(time)
        amounts.append(amount)
    }

    /// Judged with the past only, while decoding: is this frame worth a detection?
    var lastStandsOut: Bool { amounts.count > 1 && standsOut(amounts.count - 1, after: 0) }

    private func usual(_ index: Int, after: Int) -> Double {
        let first = max(1, index - Self.reach), last = min(amounts.count - 1, index + after)
        let around = (first...max(first, last)).filter { $0 != index && $0 < amounts.count }
            .map { amounts[$0] }.sorted()
        return around.isEmpty ? 0 : around[around.count / 2]
    }

    private func standsOut(_ index: Int, after: Int) -> Bool {
        amounts[index] > max(Self.smallest, Self.standsOut * usual(index, after: after))
    }

    func changes() -> [Change] {
        guard amounts.count > 1 else { return [] }
        return (1..<amounts.count).filter { standsOut($0, after: Self.reach) }.map { index in
            Change(
                ms: milliseconds(times[index]), before_ms: milliseconds(times[index - 1]),
                amount: rounded(amounts[index], 100),
                usual: rounded(usual(index, after: Self.reach), 100)
            )
        }
    }
}

/// Finds where a picture melts into another. No frame breaks with the one before it, and yet
/// nothing is left a little later of what was there: every frame in between lies on the way from
/// the first to the last, which no move of a camera does.
struct MeltSeries {
    // Seconds looked at around a frame, on each side.
    static let reach = 0.32
    // How far apart the two ends are (mean, out of 255), and how far beside the straight way from
    // one to the other a frame may be, as a share of it. Over an hour and forty minutes of a
    // hand-held film and of a seated talk: 0.16 at most in a fade, 0.25 at least in a pan.
    static let different = 12.0, aside = 0.2
    // A cut goes the whole way at once. And the same shapes in another light are the same
    // picture: under a title that darkens it, it is still alike at 0.87.
    static let leap = 0.35, alike = 0.8
    // Before this share of the way the first picture is alone, and the second one after the rest.
    static let begun: Float = 0.1

    private var around: [(time: Double, cells: [Float])] = []
    private var halfway: [Double] = []  // the middles that were looked at, for the melt going on
    private var ends = (start: 0.0, end: 0.0), amount = 0.0
    private var found: [Melt] = []
    /// The last frames are those of a melt.
    private(set) var going = false

    mutating func append(time: Double, print: Thumbprint) {
        around.append((time, print.cells))
        let first = time - 2 * Self.reach + 0.001
        while around.count > 2, around[1].time <= first { around.removeFirst() }
        let melt = around[0].time <= first ? melted() : nil
        going = melt != nil
        guard let melt else { return }
        let middle = around[around.count / 2].time
        if let last = halfway.last, middle - last > 2 * Self.reach { close() }
        if halfway.isEmpty { ends.start = melt.start }
        ends.end = melt.end
        amount = max(amount, melt.amount)
        halfway.append(middle)
    }

    mutating func melts() -> [Melt] {
        close()
        return found
    }

    private mutating func close() {
        let between = (ends.start + ends.end) / 2
        guard let half = halfway.min(by: { abs($0 - between) < abs($1 - between) }) else { return }
        found.append(Melt(
            ms: milliseconds(half), start_ms: milliseconds(ends.start),
            end_ms: milliseconds(ends.end), amount: rounded(amount, 100)))
        (halfway, amount) = ([], 0)
    }

    /// How far apart the first and the last of these frames are and when the way begins and ends,
    /// when one melts into the other.
    private func melted() -> (amount: Double, start: Double, end: Double)? {
        let first = around[0].cells, last = around[around.count - 1].cells
        let way = vDSP.subtract(last, first), length = vDSP.sumOfSquares(way)
        let amount = Double(vDSP.meanMagnitude(way))
        guard amount >= Self.different, Self.likeness(first, last) <= Self.alike else { return nil }
        var before: Float = 0, start = around[0].time, end = around[around.count - 1].time
        for frame in around.dropFirst() {
            let gone = vDSP.subtract(frame.cells, first)
            let along = vDSP.dot(gone, way) / length
            let beside = max(0, vDSP.sumOfSquares(gone) / length - along * along).squareRoot()
            guard beside <= Float(Self.aside), abs(along - before) <= Float(Self.leap)
            else { return nil }
            if along < Self.begun { start = frame.time }
            if before <= 1 - Self.begun { end = frame.time }
            before = along
        }
        return (amount, start, end)
    }

    /// 1 when two pictures have the same shapes, whatever their light.
    private static func likeness(_ one: [Float], _ other: [Float]) -> Double {
        let a = vDSP.add(-vDSP.mean(one), one), b = vDSP.add(-vDSP.mean(other), other)
        let power = (vDSP.sumOfSquares(a) * vDSP.sumOfSquares(b)).squareRoot()
        return power > 0 ? Double(vDSP.dot(a, b) / power) : 0
    }
}

// MARK: - Faces

/// Whether macOS still reads what is written in a picture. On a loaded machine it gives up after
/// long seconds (CRImageReaderError), once or every time: past three pictures, no more is asked.
final class Reader: @unchecked Sendable {
    private let lock = NSLock()
    private var count = 0
    var unread: Int { lock.withLock { count } }
    var answers: Bool { unread < 3 }
    func gaveUp() { lock.withLock { count += 1 } }
}

/// Runs Vision on several pictures at once and keeps the results by time.
final class FaceFinder: @unchecked Sendable {
    private let orientation: CGImagePropertyOrientation
    private let reader: Reader
    private let queue = DispatchQueue(label: "faces", attributes: .concurrent)
    private let slots = DispatchSemaphore(value: detectionsInFlight)
    private let group = DispatchGroup()
    private let lock = NSLock()
    private var samples: [Sample] = []
    private var failure: Error?

    init(orientation: CGImagePropertyOrientation, reader: Reader = Reader()) {
        self.orientation = orientation
        self.reader = reader
    }

    /// ``trail`` holds the few pictures before this one, in the same shot.
    func find(
        in picture: Picture, after trail: [Picture] = [], _ wanted: Wanted = Wanted(),
        _ thumbprint: Thumbprint? = nil
    ) {
        slots.wait()
        queue.async(group: group) { [self] in
            defer { slots.signal() }
            let result = Result {
                try autoreleasepool { () -> Sample in
                    var sample = try look(at: picture, after: trail.map(\.pixels), wanted)
                    if let thumbprint {
                        sample.light = thumbprint.light
                        if wanted.tones { sample.tones = thumbprint.tones(picture.pixels) }
                    }
                    return sample
                }
            }
            lock.lock()
            defer { lock.unlock() }
            switch result {
            case .success(let sample): samples.append(sample)
            case .failure(let error): failure = error
            }
        }
    }

    /// Waits for the pictures still being looked at.
    func finish() throws -> [Sample] {
        group.wait()
        if let failure { throw Failure("face detection failed: \(reason(failure))") }
        return samples.sorted { $0.ms < $1.ms }
    }

    private func look(
        at picture: Picture, after trail: [CVPixelBuffer], _ wanted: Wanted
    ) throws -> Sample {
        let pixels = picture.pixels
        let request = VNDetectFaceLandmarksRequest()
        request.revision = VNDetectFaceLandmarksRequestRevision3
        request.constellation = .constellation76Points
        let hands = VNDetectHumanHandPoseRequest()
        hands.maximumHandCount = 4
        let text = VNRecognizeTextRequest()
        text.recognitionLevel = .accurate
        text.usesLanguageCorrection = false
        var requests: [VNRequest] = [request]
        if wanted.hands { requests.append(hands) }
        var reads = wanted.text && reader.answers
        if reads { requests.append(text) }
        let outline = VNGeneratePersonSegmentationRequest()
        outline.qualityLevel = .balanced
        outline.outputPixelFormat = kCVPixelFormatType_OneComponent8
        if wanted.heads { requests.append(outline) }
        func ask(_ requests: [VNRequest]) throws {
            try VNImageRequestHandler(cvPixelBuffer: pixels, orientation: orientation).perform(requests)
        }
        do { try ask(requests) } catch where reads {
            // A picture that is not read is worth more than a whole video that is not seen.
            reads = false
            reader.gaveUp()
            try ask(requests.filter { $0 !== text })
        }
        var size = CGSize(width: CVPixelBufferGetWidth(pixels), height: CVPixelBufferGetHeight(pixels))
        if [.left, .right].contains(orientation) { size = CGSize(width: size.height, height: size.width) }
        let found = request.results ?? []
        // The pixels of a turned picture are not where its faces are said to be.
        let upright = orientation == .up
        let compared = found.count > 1 && upright ? trail + [pixels] : []
        let people = wanted.heads ? outline.results?.first?.pixelBuffer : nil
        let faces = found.map { observation -> Face in
            var face = measure(observation, in: size)
            let lips = observation.landmarks?.outerLips.flatMap { center($0, size) }
            face.stir = Patch.stir(of: face.box, lips: lips, in: compared)
            if upright, let seen = detail(of: pixels, in: face.box) {
                face.detail = seen.detail
                face.light = seen.light
            }
            if let people, let head = head(of: face.box, in: people) {
                face.head = head
                if upright { face.colours = colours(of: face.box, under: head[1], in: people, pixels) }
            }
            return face
        }.sorted { a, b in  // the largest first; of two that are as large, the one on the left
            let (first, second) = (a.box[2] * a.box[3], b.box[2] * b.box[3])
            return first == second ? a.box[0] < b.box[0] : first > second
        }
        var sample = Sample(ms: milliseconds(picture.time), faces: faces)
        if upright { sample.detail = detail(of: pixels, in: [0, 0, 1, 1])?.detail }
        if wanted.hands { sample.hands = (hands.results ?? []).compactMap(hand) }
        if reads {
            sample.text = (text.results ?? []).compactMap { line in
                guard let read = line.topCandidates(1).first else { return nil }
                let box = line.boundingBox
                return Writing(
                    box: [box.minX, 1 - box.maxY, box.width, box.height].map { rounded($0) },
                    string: read.string, confidence: rounded(Double(read.confidence), 100))
            }
        }
        return sample
    }

    /// The box around the joints of a hand that are really seen.
    private func hand(_ observation: VNHumanHandPoseObservation) -> Hand? {
        guard let joints = try? observation.recognizedPoints(.all) else { return nil }
        let seen = joints.values.filter { $0.confidence > 0.3 }
        guard seen.count >= 6 else { return nil }
        let xs = seen.map(\.location.x), ys = seen.map(\.location.y)
        return Hand(
            box: [xs.min()!, 1 - ys.max()!, xs.max()! - xs.min()!, ys.max()! - ys.min()!]
                .map { rounded($0) },
            confidence: rounded(Double(seen.reduce(0) { $0 + $1.confidence }) / Double(seen.count), 100))
    }

    private func measure(_ face: VNFaceObservation, in size: CGSize) -> Face {
        let box = face.boundingBox
        let marks = face.landmarks
        let eyes = [marks?.leftEye, marks?.rightEye].compactMap { $0.flatMap { center($0, size) } }
        return Face(
            box: [box.minX, 1 - box.maxY, box.width, box.height].map { rounded($0) },
            eyes: eyes.count == 2 ? eyes.sorted { $0[0] < $1[0] } : [],
            mouth: marks?.innerLips.flatMap { opening($0, size) }
                .map { rounded($0 / (box.height * size.height)) },
            yaw: face.yaw.map { rounded($0.doubleValue, 100) },
            confidence: rounded(Double(face.confidence), 100),
            roll: face.roll.map { rounded($0.doubleValue, 100) },
            pitch: face.pitch.map { rounded($0.doubleValue, 100) },
            marks: marks.flatMap { self.marks($0, of: box.height * size.height, in: size) }
        )
    }

    private func marks(
        _ all: VNFaceLandmarks2D, of faceHeight: Double, in size: CGSize
    ) -> Marks? {
        func place(_ point: CGPoint) -> [Double] {
            [rounded(point.x / size.width), rounded(1 - point.y / size.height)]
        }
        func pair(_ a: VNFaceLandmarkRegion2D?, _ b: VNFaceLandmarkRegion2D?)
            -> [(place: [Double], opening: Double)] {
            [a, b].compactMap { region -> (place: [Double], opening: Double)? in
                guard let region, let middle = center(region, size) else { return nil }
                return (middle, rounded((opening(region, size) ?? 0) / faceHeight))
            }.sorted { $0.place[0] < $1.place[0] }
        }
        guard let lips = all.outerLips?.pointsInImage(imageSize: size), lips.count > 3,
              let contour = all.faceContour?.pointsInImage(imageSize: size),
              let chin = contour.min(by: { $0.y < $1.y }),
              let nose = all.nose.flatMap({ center($0, size) })
        else { return nil }
        var corners = (lips[0], lips[1]), widest = 0.0
        for (index, a) in lips.enumerated() {
            for b in lips[(index + 1)...] where hypot(a.x - b.x, a.y - b.y) > widest {
                widest = hypot(a.x - b.x, a.y - b.y)
                corners = a.x <= b.x ? (a, b) : (b, a)
            }
        }
        let (a, b) = corners
        // Above the line that joins the corners, as the picture is seen: the top lip.
        func above(_ p: CGPoint) -> Double { (b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x) }
        let top = lips.max { above($0) < above($1) }!, bottom = lips.min { above($0) < above($1) }!
        let eyes = pair(all.leftEye, all.rightEye)
        return Marks(
            brows: pair(all.leftEyebrow, all.rightEyebrow).map(\.place),
            lids: eyes.map(\.opening),
            pupils: pair(all.leftPupil, all.rightPupil).map(\.place),
            lips: [a, b, top, bottom].map(place),
            chin: place(chin),
            nose: nose
        )
    }

    private func center(_ region: VNFaceLandmarkRegion2D, _ size: CGSize) -> [Double]? {
        let points = region.pointsInImage(imageSize: size)
        guard !points.isEmpty else { return nil }
        let x = points.reduce(0) { $0 + $1.x } / Double(points.count)
        let y = points.reduce(0) { $0 + $1.y } / Double(points.count)
        return [rounded(x / size.width), rounded(1 - y / size.height)]
    }

    /// How far the lips are apart, across the line that joins the corners of the mouth:
    /// a tilted head must not read as an open mouth.
    private func opening(_ lips: VNFaceLandmarkRegion2D, _ size: CGSize) -> Double? {
        let points = lips.pointsInImage(imageSize: size)
        var corners: (CGPoint, CGPoint)?
        var widest = 0.0
        for (index, a) in points.enumerated() {
            for b in points[(index + 1)...] where hypot(a.x - b.x, a.y - b.y) > widest {
                widest = hypot(a.x - b.x, a.y - b.y)
                corners = (a, b)
            }
        }
        guard let (a, b) = corners else { return nil }
        let across = points.map { ((b.x - a.x) * ($0.y - a.y) - (b.y - a.y) * ($0.x - a.x)) / widest }
        return across.max()! - across.min()!
    }
}

// MARK: - What moves in a face

/// The brightness of a face on a fixed grid, so that a small one and a large one compare.
struct Patch {
    static let side = 48, margin = 0.25  // widths of the face taken around it
    static let reach = 3                 // cells a head can travel between two frames
    private let cells: [Float]

    private init(_ pixels: CVPixelBuffer, _ box: [Double]) {
        CVPixelBufferLockBaseAddress(pixels, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(pixels, .readOnly) }
        var cells = [Float](repeating: 0, count: Self.side * Self.side)
        if let base = CVPixelBufferGetBaseAddressOfPlane(pixels, 0) {
            let luma = base.assumingMemoryBound(to: UInt8.self)
            let stride = CVPixelBufferGetBytesPerRowOfPlane(pixels, 0)
            let width = Double(CVPixelBufferGetWidth(pixels))
            let height = Double(CVPixelBufferGetHeight(pixels))
            let left = (box[0] - Self.margin * box[2]) * width
            let top = (box[1] - Self.margin * box[3]) * height
            let stepX = box[2] * (1 + 2 * Self.margin) * width / Double(Self.side)
            let stepY = box[3] * (1 + 2 * Self.margin) * height / Double(Self.side)
            // A cell wider than a pixel is the mean of a few points of it.
            let points = max(1, min(4, Int(stepY.rounded())))
            for row in 0..<Self.side {
                for column in 0..<Self.side {
                    var sum: Float = 0
                    for i in 0..<points {
                        for j in 0..<points {
                            let x = left + (Double(column) + (Double(j) + 0.5) / Double(points)) * stepX
                            let y = top + (Double(row) + (Double(i) + 0.5) / Double(points)) * stepY
                            let cx = min(max(0, x - 0.5), width - 2), cy = min(max(0, y - 0.5), height - 2)
                            let px = Int(cx), py = Int(cy)
                            let fx = Float(cx - Double(px)), fy = Float(cy - Double(py))
                            let at = luma + py * stride + px
                            sum += (Float(at[0]) * (1 - fx) + Float(at[1]) * fx) * (1 - fy)
                                + (Float(at[stride]) * (1 - fx) + Float(at[stride + 1]) * fx) * fy
                        }
                    }
                    cells[row * Self.side + column] = sum / Float(points * points)
                }
            }
        }
        self.cells = cells
    }

    /// Mean difference inside ``rows`` x ``columns``, the other patch moved by (dx, dy).
    private func difference(
        _ other: Patch, _ rows: Range<Int>, _ columns: Range<Int>, _ dx: Int, _ dy: Int
    ) -> Float {
        var sum: Float = 0, count: Float = 0
        for row in rows where (0..<Self.side).contains(row + dy) {
            for column in columns where (0..<Self.side).contains(column + dx) {
                sum += abs(cells[row * Self.side + column]
                    - other.cells[(row + dy) * Self.side + column + dx])
                count += 1
            }
        }
        return count > 0 ? sum / count : 0
    }

    /// How much the mouth, then the top of the face, change from picture to picture once
    /// the head is put back in place: what is left at the mouth is speech.
    static func stir(of box: [Double], lips: [Double]?, in pictures: [CVPixelBuffer]) -> [Double]? {
        guard pictures.count > 1, let lips else { return nil }
        func inPatch(_ place: Double, _ start: Double, _ length: Double) -> Double {
            ((place - start) / length + margin) / (1 + 2 * margin)
        }
        func cells(_ from: Double, _ to: Double) -> Range<Int> {
            let first = min(side - 2, max(0, Int(from * Double(side))))
            return first..<min(side, max(first + 2, Int(to * Double(side))))
        }
        let x = inPatch(lips[0], box[0], box[2]), y = inPatch(lips[1], box[1], box[3])
        let mouth = (rows: cells(y - 0.11, y + 0.13), columns: cells(x - 0.17, x + 0.17))
        let top = (rows: cells(0.18, 0.50), columns: cells(0.18, 0.82))
        let patches = pictures.map { Patch($0, box) }
        var moved = (mouth: Float(0), top: Float(0))
        for (before, after) in zip(patches, patches.dropFirst()) {
            var best = (cost: Float.infinity, dx: 0, dy: 0)
            for dy in -reach...reach {
                for dx in -reach...reach {
                    let cost = before.difference(after, top.rows, top.columns, dx, dy)
                        + 0.02 * Float(abs(dx) + abs(dy))
                    if cost < best.cost { best = (cost, dx, dy) }
                }
            }
            moved.mouth += before.difference(after, mouth.rows, mouth.columns, best.dx, best.dy)
            moved.top += before.difference(after, top.rows, top.columns, best.dx, best.dy)
        }
        let pairs = Float(patches.count - 1)
        return [rounded(Double(moved.mouth / pairs), 100), rounded(Double(moved.top / pairs), 100)]
    }
}

// MARK: - Voices

/// What the sound is like, ten times per second: its level, then the shape of its
/// spectrum (mel cepstrum), which differs from one voice to another.
struct VoiceMeter {
    static let stepSeconds = 0.1
    private static let rate = 16_000, hop = 160, length = 400, order: vDSP_Length = 9
    private static let bands = 30, shapes = 19
    private let bell = vDSP.window(ofType: Float.self, usingSequence: .hamming, count: length,
                                   isHalfWindow: false)
    private let triangles: [(first: Int, weights: [Float])]
    private let waves: [[Float]]
    private let fft = vDSP_create_fftsetup(order, FFTRadix(kFFTRadix2))

    init() {
        func mel(_ hertz: Double) -> Double { 2595 * log10(1 + hertz / 700) }
        let low = mel(80), high = mel(7600), size = 1 << Self.order
        let edges = (0..<Self.bands + 2).map { index -> Int in
            let at = low + (high - low) * Double(index) / Double(Self.bands + 1)
            return Int(Double(size + 1) * 700 * (pow(10, at / 2595) - 1) / Double(Self.rate))
        }
        triangles = (0..<Self.bands).map { band in
            let (a, b, c) = (edges[band], edges[band + 1], edges[band + 2])
            return (a, (a..<c).map { bin in
                bin < b ? Float(bin - a) / Float(max(1, b - a)) : Float(c - bin) / Float(max(1, c - b))
            })
        }
        waves = (1...Self.shapes).map { shape in
            (0..<Self.bands).map { Float(cos(.pi / Double(Self.bands) * (Double($0) + 0.5) * Double(shape))) }
        }
    }

    /// One row per step of the window: level, then shapes. Empty when there is no sound.
    func rows(of path: String, _ window: Window, ffmpeg: String) -> [[Double]] {
        let process = Process(), pipe = Pipe()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        process.arguments = [
            ffmpeg, "-hide_banner", "-nostats", "-nostdin", "-loglevel", "error",
            "-ss", String(format: "%.3f", window.start),
            "-t", String(format: "%.3f", window.end - window.start),
            "-i", path, "-map", "0:a:0", "-ac", "1", "-ar", "\(Self.rate)", "-f", "f32le", "pipe:1",
        ]
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = pipe
        process.standardError = FileHandle.nullDevice
        guard (try? process.run()) != nil else { return [] }
        let input = pipe.fileHandleForReading.fileDescriptor
        let hops = Int(Self.stepSeconds * Double(Self.rate)) / Self.hop
        var rows: [[Double]] = [], sums = [Float](repeating: 0, count: Self.shapes + 1), added = 0
        func close() {
            rows.append(sums.map { rounded(Double($0) / Double(added), 100) })
            (sums, added) = ([Float](repeating: 0, count: sums.count), 0)
        }
        // One minute at a time: three hours of sound are more than a gigabyte.
        var minute = [Float](repeating: 0, count: 60 * Self.rate), sound: [Float] = []
        var before: Float = 0, read = minute.count
        while read == minute.count {
            read = minute.withUnsafeMutableBytes { readFully(input, $0.baseAddress!, $0.count) }
                / MemoryLayout<Float>.size
            // Voices lose their high notes with distance: put them back.
            for value in minute[..<read] {
                sound.append(value - 0.97 * before)
                before = value
            }
            var start = 0
            while start + Self.length <= sound.count {
                for (column, value) in spectrum(sound, at: start).enumerated() { sums[column] += value }
                added += 1
                if added == hops { close() }
                start += Self.hop
            }
            sound.removeFirst(start)
        }
        if added > 0 { close() }
        process.waitUntilExit()
        return rows
    }

    private func spectrum(_ sound: [Float], at start: Int) -> [Float] {
        let size = 1 << Self.order
        var real = [Float](repeating: 0, count: size / 2), imaginary = real
        for index in 0..<Self.length {
            let value = sound[start + index] * bell[index]
            if index % 2 == 0 { real[index / 2] = value } else { imaginary[index / 2] = value }
        }
        var power = [Float](repeating: 0, count: size / 2)
        real.withUnsafeMutableBufferPointer { re in
            imaginary.withUnsafeMutableBufferPointer { im in
                var split = DSPSplitComplex(realp: re.baseAddress!, imagp: im.baseAddress!)
                vDSP_fft_zrip(fft!, &split, 1, Self.order, FFTDirection(kFFTDirection_Forward))
                vDSP_zvmags(&split, 1, &power, 1, vDSP_Length(size / 2))
            }
        }
        let levels = triangles.map { triangle -> Float in
            log(vDSP.dot(triangle.weights, power[triangle.first..<triangle.first + triangle.weights.count])
                / 4 + 1e-8)
        }
        return [vDSP.mean(levels)] + waves.map { vDSP.dot($0, levels) }
    }
}

// MARK: - Main

func reason(_ error: Error?) -> String {
    guard let error else { return "unknown reason" }
    if let failure = error as? Failure { return failure.description }
    let detail = error as NSError
    return "\(detail.domain) \(detail.code)"
}

/// Seconds between a cut and the first picture read for its writing, and between that one
/// and the next. The gap doubles each time, up to what --text says: a title comes with a cut
/// more often than in the middle of a long shot.
let textDelay = 0.4, firstTextGap = 2.0

func survey(
    _ windows: [Window], of source: PictureSource, options: Options, voice: (Window) -> [[Double]]
) throws -> Report {
    var size = CGSize.zero
    let fps = options.fps, reader = Reader()
    let reports = try windows.map { window -> WindowReport in
        let finder = FaceFinder(orientation: source.orientation, reader: reader)
        var series = ChangeSeries(), melts = MeltSeries(), melting = false
        var previous: (picture: Picture, print: Thumbprint, looked: Bool)?
        var tick = 0
        var trail: [Picture] = []
        var nextText = window.start, textGap = firstTextGap
        var lastTones = -Double.infinity, lastHeads = -Double.infinity
        try source.read(window) { picture in
            autoreleasepool {
                let thumbprint = Thumbprint(picture.pixels)
                series.append(time: picture.time, amount: previous?.print.distance(to: thumbprint) ?? 0)
                let due = picture.time >= window.start + Double(tick) / fps - 0.0005
                let broken = series.lastStandsOut
                melts.append(time: picture.time, print: thumbprint)
                if melts.going {
                    (nextText, textGap) = (picture.time + textDelay, firstTextGap)
                } else if melting {  // the new picture is there, whole
                    (lastTones, lastHeads) = (-Double.infinity, -Double.infinity)
                }
                melting = melts.going
                if let previous, broken, !previous.looked {
                    finder.find(in: previous.picture, Wanted(hands: options.hands), previous.print)
                }
                if broken { trail = [] }
                if due || broken {
                    var wanted = Wanted(hands: options.hands)
                    if options.text > 0 {
                        // A title slides in: the picture right after a cut is too early.
                        if broken { (nextText, textGap) = (picture.time + textDelay, firstTextGap) }
                        if picture.time >= nextText {
                            wanted.text = true
                            nextText = picture.time + min(textGap, options.text)
                            textGap *= 2
                        }
                    }
                    if options.tones > 0, broken || picture.time - lastTones >= options.tones {
                        wanted.tones = true
                        lastTones = picture.time
                    }
                    if options.heads > 0, broken || picture.time - lastHeads >= options.heads {
                        wanted.heads = true
                        lastHeads = picture.time
                    }
                    finder.find(in: picture, after: trail, wanted, thumbprint)
                    trail = []
                }
                if picture.time - (trail.last?.time ?? -1) >= trailStep {
                    trail = trail.suffix(trailLength - 1) + [picture]
                }
                while window.start + Double(tick) / fps - 0.0005 <= picture.time { tick += 1 }
                previous = (picture, thumbprint, due || broken)
            }
        }
        if let previous {
            if !previous.looked {
                finder.find(in: previous.picture, Wanted(hands: options.hands), previous.print)
            }
            size = CGSize(width: CVPixelBufferGetWidth(previous.picture.pixels),
                          height: CVPixelBufferGetHeight(previous.picture.pixels))
        }
        return WindowReport(
            start_ms: milliseconds(window.start), end_ms: milliseconds(window.end),
            frames: try finder.finish(), changes: series.changes(), melts: melts.melts(),
            voice: voice(window)
        )
    }
    guard size.width > 0 else { throw Failure("no picture in the windows") }
    if [.left, .right].contains(source.orientation) {
        size = CGSize(width: size.height, height: size.width)
    }
    return Report(decoder: source.name, width: Int(size.width), height: Int(size.height),
                  unread: reader.unread, windows: reports)
}

/// Looks for a face in an empty picture: loads the models as a real run does.
func checkVision() throws {
    var pixels: CVPixelBuffer?
    CVPixelBufferCreate(nil, 640, 360, kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange, nil, &pixels)
    guard let pixels else { throw Failure("no memory for a picture") }
    let finder = FaceFinder(orientation: .up)
    finder.find(in: Picture(time: 0, pixels: pixels))
    _ = try finder.finish()
}

/// Stops this tool as soon as the program that started it is gone: a worker killed at once has
/// no time to stop what it was waiting for, and nobody would read the answer. ffmpeg stops too,
/// at the first picture it cannot hand over.
func stopWithParent() -> DispatchSourceProcess? {
    let parent = getppid()
    guard parent > 1 else { return nil }
    let watch = DispatchSource.makeProcessSource(identifier: parent, eventMask: .exit)
    watch.setEventHandler { _exit(1) }
    watch.resume()
    if getppid() != parent { _exit(1) }  // gone before the watch began
    return watch
}

struct Options {
    var video = ""
    var windows: [Window] = []
    var fps = 6.0
    var ffmpeg = "ffmpeg"
    var decoder = "auto"
    var hands = false
    var text = 0.0   // seconds between two pictures read for their writing, 0: never
    var tones = 0.0  // the same for the colours of the picture
    var heads = 0.0  // the same for the outline of the heads

    init(_ arguments: [String]) throws {
        var rest = arguments[...]
        func value(_ name: String) throws -> String {
            guard let value = rest.popFirst() else { throw Failure("\(name) needs a value") }
            return value
        }
        while let argument = rest.popFirst() {
            switch argument {
            case "--fps":
                guard let fps = Double(try value(argument)), (0.5...30).contains(fps) else {
                    throw Failure("--fps must be between 0.5 and 30")
                }
                self.fps = fps
            case "--ffmpeg": ffmpeg = try value(argument)
            case "--hands": hands = true
            case "--text", "--tones", "--heads":
                guard let seconds = Double(try value(argument)), seconds >= 0 else {
                    throw Failure("\(argument) needs a number of seconds")
                }
                switch argument {
                case "--text": text = seconds
                case "--tones": tones = seconds
                default: heads = seconds
                }
            case "--width":
                guard let width = Int(try value(argument)), (320...3840).contains(width) else {
                    throw Failure("--width must be between 320 and 3840")
                }
                maxPictureWidth = width
            case "--decoder":
                decoder = try value(argument)
                guard ["auto", "avfoundation", "ffmpeg"].contains(decoder) else {
                    throw Failure("unknown decoder \(decoder)")
                }
            case "--window":
                let bounds = try value(argument).split(separator: ":").compactMap { Double($0) }
                guard bounds.count == 2, bounds[0] >= 0, bounds[1] > bounds[0] else {
                    throw Failure("--window must be START_MS:END_MS")
                }
                windows.append(Window(start: bounds[0] / 1000, end: bounds[1] / 1000))
            default:
                guard video.isEmpty, !argument.hasPrefix("--") else {
                    throw Failure("unexpected argument \(argument)")
                }
                video = argument
            }
        }
        guard !video.isEmpty, !windows.isEmpty else {
            throw Failure("usage: facemap [--fps N] [--ffmpeg PATH] [--decoder NAME] [--width N] "
                + "[--hands] [--text SECONDS] [--tones SECONDS] [--heads SECONDS] "
                + "--window START_MS:END_MS [...] VIDEO")
        }
        guard FileManager.default.isReadableFile(atPath: video) else {
            throw Failure("cannot read the video file")
        }
    }
}

do {
    if CommandLine.arguments.dropFirst() == ["--check"] {
        try checkVision()
        print("ready")
        exit(0)
    }
    let options = try Options(Array(CommandLine.arguments.dropFirst()))
    let watch = stopWithParent()
    defer { watch?.cancel() }
    let meter = VoiceMeter()
    let voice = { meter.rows(of: options.video, $0, ffmpeg: options.ffmpeg) }
    var report: Report?
    if options.decoder != "ffmpeg" {
        do {
            let source = try await AssetSource(path: options.video)
            report = try survey(options.windows, of: source, options: options, voice: voice)
        } catch where options.decoder == "auto" {
            FileHandle.standardError.write(Data("avfoundation: \(reason(error)), using ffmpeg\n".utf8))
        }
    }
    if report == nil {
        let source = PipedSource(path: options.video, ffmpeg: options.ffmpeg)
        report = try survey(options.windows, of: source, options: options, voice: voice)
    }
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys]
    FileHandle.standardOutput.write(try encoder.encode(report))
    FileHandle.standardOutput.write(Data("\n".utf8))
} catch {
    FileHandle.standardError.write(Data("facemap: \(reason(error))\n".utf8))
    exit(1)
}
