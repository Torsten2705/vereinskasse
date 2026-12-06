// Werkzeug für die fertige MP4:
//   werkzeug bilder <video.mp4> <ordner> 10,60,120     → Einzelbilder aus dem Video (Kontrolle)
//   werkzeug klein  <video.mp4> <ziel.mp4> <breite> <höhe> <video-bitrate>   → neu kodieren (H.264 + AAC 128 kbit/s)
import AVFoundation
import AppKit

let a = CommandLine.arguments
let quelle = AVURLAsset(url: URL(fileURLWithPath: a[2]))

if a[1] == "bilder" {
    let gen = AVAssetImageGenerator(asset: quelle)
    gen.requestedTimeToleranceBefore = .zero; gen.requestedTimeToleranceAfter = .zero
    for t in a[4].split(separator: ",").map({ Double($0)! }) {
        let bild = try! gen.copyCGImage(at: CMTime(seconds: t, preferredTimescale: 600), actualTime: nil)
        let rep = NSBitmapImageRep(cgImage: bild)
        try! rep.representation(using: .jpeg, properties: [.compressionFactor: 0.8])!
            .write(to: URL(fileURLWithPath: a[3]).appendingPathComponent(String(format: "video_%05.1f.jpg", t)))
        print("Bild bei \(t) s: \(bild.width)×\(bild.height)")
    }
    print("Dauer: \(CMTimeGetSeconds(quelle.duration)) s, Tonspuren: \(quelle.tracks(withMediaType: .audio).count), Videospuren: \(quelle.tracks(withMediaType: .video).count)")
    exit(0)
}

// ---- neu kodieren
let ziel = URL(fileURLWithPath: a[3])
let breite = Int(a[4])!, hoehe = Int(a[5])!, rate = Int(a[6])!
try? FileManager.default.removeItem(at: ziel)
let leser = try! AVAssetReader(asset: quelle)
let vSpur = quelle.tracks(withMediaType: .video)[0], tSpur = quelle.tracks(withMediaType: .audio)[0]
let vAus = AVAssetReaderTrackOutput(track: vSpur, outputSettings: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA])
let tAus = AVAssetReaderTrackOutput(track: tSpur, outputSettings: [AVFormatIDKey: kAudioFormatLinearPCM])
leser.add(vAus); leser.add(tAus)
let schreiber = try! AVAssetWriter(outputURL: ziel, fileType: .mp4)
schreiber.shouldOptimizeForNetworkUse = true
let vEin = AVAssetWriterInput(mediaType: .video, outputSettings: [
    AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: breite, AVVideoHeightKey: hoehe,
    AVVideoScalingModeKey: AVVideoScalingModeResizeAspect,
    AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: rate, AVVideoProfileLevelKey: AVVideoProfileLevelH264HighAutoLevel, AVVideoMaxKeyFrameIntervalKey: 90]])
let tEin = AVAssetWriterInput(mediaType: .audio, outputSettings: [AVFormatIDKey: kAudioFormatMPEG4AAC, AVSampleRateKey: 44100, AVNumberOfChannelsKey: 1, AVEncoderBitRateKey: 128000])
vEin.expectsMediaDataInRealTime = false; tEin.expectsMediaDataInRealTime = false
schreiber.add(vEin); schreiber.add(tEin)
leser.startReading(); schreiber.startWriting(); schreiber.startSession(atSourceTime: .zero)
let gruppe = DispatchGroup()
for (ein, aus, name) in [(vEin, vAus, "video"), (tEin, tAus, "ton")] {
    gruppe.enter()
    ein.requestMediaDataWhenReady(on: DispatchQueue(label: name)) {
        while ein.isReadyForMoreMediaData {
            if let probe = aus.copyNextSampleBuffer() { ein.append(probe) } else { ein.markAsFinished(); gruppe.leave(); return }
        }
    }
}
gruppe.wait()
let fertig = DispatchSemaphore(value: 0)
schreiber.finishWriting { fertig.signal() }
fertig.wait()
let groesse = (try! FileManager.default.attributesOfItem(atPath: ziel.path)[.size] as! NSNumber).doubleValue / 1_000_000
print(String(format: "%@: %.1f MB, Status %@", ziel.lastPathComponent, groesse, schreiber.status == .completed ? "OK" : "FEHLER \(String(describing: schreiber.error))"))
