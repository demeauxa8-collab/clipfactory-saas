// facemap: where the faces are in chosen windows of a video, as one JSON object.
//
//   facemap [--fps 6] [--ffmpeg PATH] [--decoder auto|avfoundation|ffmpeg]
//           --window START_MS:END_MS [--window START_MS:END_MS ...] VIDEO
//   facemap --check        is Vision usable on this machine, in this session?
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
let maxPictureWidth = 1280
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
}

struct Sample: Encodable {
    let ms: Double
    let faces: [Face]
}

/// A frame that does not look like the one before it.
struct Change: Encodable {
    let ms: Double           // the first frame of the new picture
    let before_ms: Double    // the last frame of the old one
    let amount: Double       // mean difference of brightness, out of 255
    let usual: Double        // what neighbouring frames differ by
}

struct WindowReport: Encodable {
    let start_ms: Double
    let end_ms: Double
    let frames: [Sample]
    let changes: [Change]
    let voice: [[Double]]    // one row per step of VoiceMeter, empty without sound
}

struct Report: Encodable {
    let version = 2
    let voice_step_ms = VoiceMeter.stepSeconds * 1000
    let decoder: String
    let width: Int
    let height: Int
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
                guard readFully(input, base, rows * width) else { return false }
            } else {
                for row in 0..<rows {
                    guard readFully(input, base + row * stride, width) else { return false }
                }
            }
        }
        return true
    }
}

func readFully(_ input: Int32, _ base: UnsafeMutableRawPointer, _ count: Int) -> Bool {
    var done = 0
    while done < count {
        let got = Darwin.read(input, base + done, count - done)
        if got < 0 && errno == EINTR { continue }
        if got <= 0 { return false }
        done += got
    }
    return true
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
            var pending = Data()
            while true {
                let chunk = handle.availableData
                pending.append(chunk)
                while let end = pending.firstIndex(of: 0x0A) {
                    take(String(decoding: pending[pending.startIndex..<end], as: UTF8.self))
                    pending.removeSubrange(pending.startIndex...end)
                }
                if chunk.isEmpty { break }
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

// MARK: - Faces

/// Runs Vision on several pictures at once and keeps the results by time.
final class FaceFinder: @unchecked Sendable {
    private let orientation: CGImagePropertyOrientation
    private let queue = DispatchQueue(label: "faces", attributes: .concurrent)
    private let slots = DispatchSemaphore(value: detectionsInFlight)
    private let group = DispatchGroup()
    private let lock = NSLock()
    private var samples: [Sample] = []
    private var failure: Error?

    init(orientation: CGImagePropertyOrientation) { self.orientation = orientation }

    /// ``trail`` holds the few pictures before this one, in the same shot.
    func find(in picture: Picture, after trail: [Picture] = []) {
        slots.wait()
        queue.async(group: group) { [self] in
            defer { slots.signal() }
            let result = Result {
                try autoreleasepool { try faces(in: picture.pixels, after: trail.map(\.pixels)) }
            }
            lock.lock()
            defer { lock.unlock() }
            switch result {
            case .success(let faces):
                samples.append(Sample(ms: milliseconds(picture.time), faces: faces))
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

    private func faces(in pixels: CVPixelBuffer, after trail: [CVPixelBuffer]) throws -> [Face] {
        let request = VNDetectFaceLandmarksRequest()
        request.revision = VNDetectFaceLandmarksRequestRevision3
        request.constellation = .constellation76Points
        try VNImageRequestHandler(cvPixelBuffer: pixels, orientation: orientation).perform([request])
        var size = CGSize(width: CVPixelBufferGetWidth(pixels), height: CVPixelBufferGetHeight(pixels))
        if [.left, .right].contains(orientation) { size = CGSize(width: size.height, height: size.width) }
        let found = request.results ?? []
        // The pixels of a turned picture are not where its faces are said to be.
        let compared = found.count > 1 && orientation == .up ? trail + [pixels] : []
        return found.map { observation in
            var face = measure(observation, in: size)
            let lips = observation.landmarks?.outerLips.flatMap { center($0, size) }
            face.stir = Patch.stir(of: face.box, lips: lips, in: compared)
            return face
        }.sorted { $0.box[2] * $0.box[3] > $1.box[2] * $1.box[3] }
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
            confidence: rounded(Double(face.confidence), 100)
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
        let bytes = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        var sound = [Float](repeating: 0, count: bytes.count / MemoryLayout<Float>.size)
        _ = sound.withUnsafeMutableBytes { bytes.copyBytes(to: $0) }
        guard sound.count > Self.length else { return [] }
        // Voices lose their high notes with distance: put them back.
        for index in stride(from: sound.count - 1, to: 0, by: -1) { sound[index] -= 0.97 * sound[index - 1] }
        let hops = Int(Self.stepSeconds * Double(Self.rate)) / Self.hop
        let spectra = (0...(sound.count - Self.length) / Self.hop).map { spectrum(sound, at: $0 * Self.hop) }
        return stride(from: 0, to: spectra.count, by: hops).map { first in
            let step = spectra[first..<min(first + hops, spectra.count)]
            return (0...Self.shapes).map { column in
                rounded(Double(step.reduce(0) { $0 + $1[column] }) / Double(step.count), 100)
            }
        }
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

func survey(
    _ windows: [Window], of source: PictureSource, fps: Double, voice: (Window) -> [[Double]]
) throws -> ([WindowReport], CGSize) {
    var size = CGSize.zero
    let reports = try windows.map { window -> WindowReport in
        let finder = FaceFinder(orientation: source.orientation)
        var series = ChangeSeries()
        var previous: (picture: Picture, print: Thumbprint, looked: Bool)?
        var tick = 0
        var trail: [Picture] = []
        try source.read(window) { picture in
            autoreleasepool {
                let thumbprint = Thumbprint(picture.pixels)
                series.append(time: picture.time, amount: previous?.print.distance(to: thumbprint) ?? 0)
                let due = picture.time >= window.start + Double(tick) / fps - 0.0005
                let broken = series.lastStandsOut
                if let previous, broken, !previous.looked { finder.find(in: previous.picture) }
                if broken { trail = [] }
                if due || broken {
                    finder.find(in: picture, after: trail)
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
            if !previous.looked { finder.find(in: previous.picture) }
            size = CGSize(width: CVPixelBufferGetWidth(previous.picture.pixels),
                          height: CVPixelBufferGetHeight(previous.picture.pixels))
        }
        return WindowReport(
            start_ms: milliseconds(window.start), end_ms: milliseconds(window.end),
            frames: try finder.finish(), changes: series.changes(), voice: voice(window)
        )
    }
    guard size.width > 0 else { throw Failure("no picture in the windows") }
    if [.left, .right].contains(source.orientation) {
        size = CGSize(width: size.height, height: size.width)
    }
    return (reports, size)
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

struct Options {
    var video = ""
    var windows: [Window] = []
    var fps = 6.0
    var ffmpeg = "ffmpeg"
    var decoder = "auto"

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
            throw Failure("usage: facemap [--fps N] [--ffmpeg PATH] [--decoder NAME] "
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
    let meter = VoiceMeter()
    let voice = { meter.rows(of: options.video, $0, ffmpeg: options.ffmpeg) }
    var report: Report?
    if options.decoder != "ffmpeg" {
        do {
            let source = try await AssetSource(path: options.video)
            let (windows, size) = try survey(
                options.windows, of: source, fps: options.fps, voice: voice)
            report = Report(decoder: source.name, width: Int(size.width), height: Int(size.height),
                            windows: windows)
        } catch where options.decoder == "auto" {
            FileHandle.standardError.write(Data("avfoundation: \(reason(error)), using ffmpeg\n".utf8))
        }
    }
    if report == nil {
        let source = PipedSource(path: options.video, ffmpeg: options.ffmpeg)
        let (windows, size) = try survey(
                options.windows, of: source, fps: options.fps, voice: voice)
        report = Report(decoder: source.name, width: Int(size.width), height: Int(size.height),
                        windows: windows)
    }
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys]
    FileHandle.standardOutput.write(try encoder.encode(report))
    FileHandle.standardOutput.write(Data("\n".utf8))
} catch {
    FileHandle.standardError.write(Data("facemap: \(reason(error))\n".utf8))
    exit(1)
}
