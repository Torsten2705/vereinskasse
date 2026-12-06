// Video-Renderer: zeitplan.json + Bilder + ton.wav → MP4 (H.264, 1920×1080, 30 fps, AAC)
// Aufruf: swift video.swift <zeitplan.json> <ton.wav> <ausgabe.mp4>
import AVFoundation
import AppKit
import CoreText
import Foundation

let args = CommandLine.arguments
let plan = try! JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: args[1]))) as! [String: Any]
let tonURL = URL(fileURLWithPath: args[2])
let zielURL = URL(fileURLWithPath: args[3])
let nurVideoURL = zielURL.deletingPathExtension().appendingPathExtension("ohneton.mp4")

let W = 1920, H = 1080, FPS = 30
let dauer = plan["dauer"] as! Double
let bilder = plan["bilder"] as! [[String: Any]]
let untertitel = plan["untertitel"] as! [[String: Any]]

// Bildschirmbereich (oben, mit Rand) und Untertitel-Band darunter, Koordinaten von oben links
let feld = CGRect(x: 160, y: 28, width: 1600, height: 900)
let blau = CGColor(red: 0x38 / 255.0, green: 0x6F / 255.0, blue: 0xB1 / 255.0, alpha: 1)
let gelb = CGColor(red: 0xF2 / 255.0, green: 0xB7 / 255.0, blue: 0x05 / 255.0, alpha: 1)

var cache: [String: CGImage] = [:]
func bild(_ pfad: String) -> CGImage {
    if let b = cache[pfad] { return b }
    let src = CGImageSourceCreateWithURL(URL(fileURLWithPath: pfad) as CFURL, nil)!
    let b = CGImageSourceCreateImageAtIndex(src, 0, nil)!
    cache[pfad] = b
    return b
}

// Umrechnung: oben-links-Koordinaten → CoreGraphics (unten links)
func r(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) -> CGRect { CGRect(x: x, y: CGFloat(H) - y - h, width: w, height: h) }
func p(_ x: CGFloat, _ y: CGFloat) -> CGPoint { CGPoint(x: x, y: CGFloat(H) - y) }
func glatt(_ x: Double) -> Double { let v = max(0, min(1, x)); return v * v * (3 - 2 * v) }

// Zoom je Bild: langsam von 1.00 auf 1.035, zum Hinweis-Punkt hin (falls vorhanden)
func zoom(_ b: [String: Any], _ t: Double) -> (CGFloat, CGPoint) {
    let von = b["von"] as! Double, bis = b["bis"] as! Double
    let tafel = b["tafel"] as! Bool
    let f = CGFloat(1.0 + (tafel ? 0.02 : 0.035) * glatt((t - von) / max(0.1, bis - von)))
    var anker = CGPoint(x: 960, y: 540)
    if let h = b["hinweis"] as? [Double] { anker = CGPoint(x: (960 + h[0]) / 2, y: (540 + h[1]) / 2) }
    return (f, anker)
}

// Bildpunkt (Quelle 1920×1080) → Punkt im Video (oben links)
func abbilden(_ q: CGPoint, _ f: CGFloat, _ anker: CGPoint) -> CGPoint {
    let s = feld.width / 1920
    let x = feld.minX + (anker.x + (q.x - anker.x) * f) * s
    let y = feld.minY + (anker.y + (q.y - anker.y) * f) * s
    return CGPoint(x: x, y: y)
}

func zeichneBild(_ ctx: CGContext, _ b: [String: Any], _ t: Double, _ alpha: CGFloat) {
    let (f, anker) = zoom(b, t)
    let s = feld.width / 1920
    let breite = 1920 * f * s, hoehe = 1080 * f * s
    let x = feld.minX + (anker.x - anker.x * f) * s
    let y = feld.minY + (anker.y - anker.y * f) * s
    ctx.saveGState()
    ctx.setAlpha(alpha)
    let pfad = CGPath(roundedRect: r(feld.minX, feld.minY, feld.width, feld.height), cornerWidth: 18, cornerHeight: 18, transform: nil)
    ctx.addPath(pfad); ctx.clip()
    ctx.interpolationQuality = .high
    ctx.draw(bild(b["bild"] as! String), in: r(x, y, breite, hoehe))
    ctx.restoreGState()
}

func kreis(_ ctx: CGContext, _ m: CGPoint, _ radius: CGFloat, _ farbe: CGColor, _ alpha: CGFloat, _ linie: CGFloat, gefuellt: Bool = false) {
    ctx.saveGState()
    ctx.setAlpha(alpha)
    let rr = CGRect(x: m.x - radius, y: CGFloat(H) - m.y - radius, width: radius * 2, height: radius * 2)
    if gefuellt { ctx.setFillColor(farbe); ctx.fillEllipse(in: rr) }
    ctx.setStrokeColor(farbe); ctx.setLineWidth(linie); ctx.strokeEllipse(in: rr)
    ctx.restoreGState()
}

func untertitelZeichnen(_ ctx: CGContext, _ text: String, _ alpha: CGFloat) {
    let font = NSFont(name: "Avenir Next Demi Bold", size: 34) ?? NSFont.boldSystemFont(ofSize: 34)
    let stil = NSMutableParagraphStyle(); stil.alignment = .center; stil.lineSpacing = 2
    let attr = NSAttributedString(string: text, attributes: [.font: font, .foregroundColor: NSColor.white, .paragraphStyle: stil])
    let setter = CTFramesetterCreateWithAttributedString(attr)
    let maxB: CGFloat = 1560
    let groesse = CTFramesetterSuggestFrameSizeWithConstraints(setter, CFRange(location: 0, length: 0), nil, CGSize(width: maxB, height: 400), nil)
    let tb = ceil(groesse.width), th = ceil(groesse.height)
    let kastenY: CGFloat = 1000 - th / 2
    ctx.saveGState()
    ctx.setAlpha(alpha)
    let kasten = r(960 - tb / 2 - 26, kastenY - 12, tb + 52, th + 24)
    ctx.setFillColor(CGColor(red: 0.04, green: 0.10, blue: 0.19, alpha: 0.78))
    ctx.addPath(CGPath(roundedRect: kasten, cornerWidth: 14, cornerHeight: 14, transform: nil)); ctx.fillPath()
    let rahmen = CGPath(rect: r(960 - tb / 2, kastenY, tb, th), transform: nil)
    let frame = CTFramesetterCreateFrame(setter, CFRange(location: 0, length: 0), rahmen, nil)
    CTFrameDraw(frame, ctx)
    ctx.restoreGState()
}

func hintergrund(_ ctx: CGContext) {
    let farben = [CGColor(red: 0x1d / 255.0, green: 0x3f / 255.0, blue: 0x6e / 255.0, alpha: 1), CGColor(red: 0x0B / 255.0, green: 0x1A / 255.0, blue: 0x30 / 255.0, alpha: 1)] as CFArray
    let verlauf = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(), colors: farben, locations: [0, 1])!
    ctx.drawRadialGradient(verlauf, startCenter: p(960, 300), startRadius: 0, endCenter: p(960, 300), endRadius: 1300, options: [.drawsAfterEndLocation])
    ctx.setFillColor(blau.copy(alpha: 0.35)!)
    ctx.move(to: p(1290, 1080)); ctx.addLine(to: p(1665, 1080)); ctx.addLine(to: p(2175, 0)); ctx.addLine(to: p(1800, 0)); ctx.closePath(); ctx.fillPath()
}

func frame(_ ctx: CGContext, _ t: Double) {
    hintergrund(ctx)
    // Schatten unter dem Bildschirm
    ctx.saveGState()
    ctx.setShadow(offset: CGSize(width: 0, height: -14), blur: 40, color: CGColor(gray: 0, alpha: 0.5))
    ctx.setFillColor(CGColor(gray: 0.1, alpha: 1))
    ctx.addPath(CGPath(roundedRect: r(feld.minX, feld.minY, feld.width, feld.height), cornerWidth: 18, cornerHeight: 18, transform: nil)); ctx.fillPath()
    ctx.restoreGState()

    let i = bilder.lastIndex(where: { ($0["von"] as! Double) <= t }) ?? 0
    let b = bilder[i]
    let von = b["von"] as! Double, bis = b["bis"] as! Double
    let ueberblendung = 0.4
    if i > 0 && t < von + ueberblendung {
        zeichneBild(ctx, bilder[i - 1], t, 1)
        zeichneBild(ctx, b, t, CGFloat(glatt((t - von) / ueberblendung)))
    } else {
        zeichneBild(ctx, b, t, 1)
    }

    // Tipp-Animation am Ende dieses Bildes, wenn das nächste Bild durch einen Tipp entsteht
    if i + 1 < bilder.count, let tp = bilder[i + 1]["tipp_vorher"] as? [Double] {
        let rest = bis - t
        if rest < 1.0 {
            let (f, anker) = zoom(b, t)
            let m = abbilden(CGPoint(x: tp[0], y: tp[1]), f, anker)
            let fortschritt = CGFloat(1.0 - rest / 1.0)
            kreis(ctx, m, 18, gelb, 0.9 * min(1, fortschritt * 4), 0, gefuellt: true)
            kreis(ctx, m, 22 + 46 * fortschritt, gelb, 1 - fortschritt, 6)
            kreis(ctx, m, 18, CGColor(gray: 1, alpha: 1), min(1, fortschritt * 4), 3)
        }
    }
    // Pulsierender Hinweis auf diesem Bild
    if let h = b["hinweis"] as? [Double], t > von + 0.6 {
        let (f, anker) = zoom(b, t)
        let m = abbilden(CGPoint(x: h[0], y: h[1]), f, anker)
        let phase = CGFloat((t - von - 0.6).truncatingRemainder(dividingBy: 1.4) / 1.4)
        kreis(ctx, m, 30 + 50 * phase, gelb, 1 - phase, 7)
        kreis(ctx, m, 30, gelb, 0.9, 5)
    }

    // Untertitel
    if let u = untertitel.first(where: { t >= ($0["von"] as! Double) - 0.15 && t <= ($0["bis"] as! Double) + 0.25 }) {
        let a = min(1, (t - (u["von"] as! Double) + 0.15) / 0.2, ((u["bis"] as! Double) + 0.25 - t) / 0.2)
        untertitelZeichnen(ctx, u["text"] as! String, CGFloat(max(0, a)))
    }

    // Fortschrittsbalken
    ctx.setFillColor(CGColor(gray: 1, alpha: 0.12)); ctx.fill(r(0, CGFloat(H) - 6, CGFloat(W), 6))
    ctx.setFillColor(blau); ctx.fill(r(0, CGFloat(H) - 6, CGFloat(W) * CGFloat(t / dauer), 6))

    // Ein- und Ausblenden
    let schwarz = max(0, 1 - t / 0.8, 1 - (dauer - t) / 1.2)
    if schwarz > 0 { ctx.setFillColor(CGColor(gray: 0, alpha: CGFloat(min(1, schwarz)))); ctx.fill(CGRect(x: 0, y: 0, width: W, height: H)) }
}

// ------------------------------------------------------------------ Vorschau: einzelne Bilder als PNG
// swift video.swift plan.json ton.wav <ordner> 12.5,64.0,...
if args.count > 4 {
    for zeit in args[4].split(separator: ",").map({ Double($0)! }) {
        let ctx = CGContext(data: nil, width: W, height: H, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                            bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)!
        frame(ctx, zeit)
        let ziel = URL(fileURLWithPath: args[3]).appendingPathComponent(String(format: "frame_%06.1f.png", zeit))
        let dest = CGImageDestinationCreateWithURL(ziel as CFURL, "public.png" as CFString, 1, nil)!
        CGImageDestinationAddImage(dest, ctx.makeImage()!, nil)
        CGImageDestinationFinalize(dest)
        print("Vorschau:", ziel.lastPathComponent)
    }
    exit(0)
}

// ------------------------------------------------------------------ Video schreiben
try? FileManager.default.removeItem(at: nurVideoURL)
let writer = try! AVAssetWriter(outputURL: nurVideoURL, fileType: .mp4)
let einstellungen: [String: Any] = [AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: W, AVVideoHeightKey: H,
                                   AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: 9_000_000, AVVideoProfileLevelKey: AVVideoProfileLevelH264HighAutoLevel,
                                                                     AVVideoMaxKeyFrameIntervalKey: 60]]
let eingang = AVAssetWriterInput(mediaType: .video, outputSettings: einstellungen)
eingang.expectsMediaDataInRealTime = false
let adapter = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: eingang, sourcePixelBufferAttributes: [
    kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA, kCVPixelBufferWidthKey as String: W, kCVPixelBufferHeightKey as String: H])
writer.add(eingang)
writer.startWriting()
writer.startSession(atSourceTime: .zero)

let anzahl = Int(ceil(dauer * Double(FPS)))
let farbraum = CGColorSpaceCreateDeviceRGB()
let startZeit = Date()
for n in 0..<anzahl {
    while !eingang.isReadyForMoreMediaData { Thread.sleep(forTimeInterval: 0.002) }
    var puffer: CVPixelBuffer?
    CVPixelBufferPoolCreatePixelBuffer(nil, adapter.pixelBufferPool!, &puffer)
    let pb = puffer!
    CVPixelBufferLockBaseAddress(pb, [])
    let ctx = CGContext(data: CVPixelBufferGetBaseAddress(pb), width: W, height: H, bitsPerComponent: 8,
                        bytesPerRow: CVPixelBufferGetBytesPerRow(pb), space: farbraum,
                        bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)!
    autoreleasepool { frame(ctx, Double(n) / Double(FPS)) }
    CVPixelBufferUnlockBaseAddress(pb, [])
    adapter.append(pb, withPresentationTime: CMTime(value: CMTimeValue(n), timescale: CMTimeScale(FPS)))
    if n % 300 == 0 { print("Bild \(n)/\(anzahl)  (\(Int(Date().timeIntervalSince(startZeit))) s)"); fflush(stdout) }
}
eingang.markAsFinished()
let fertig = DispatchSemaphore(value: 0)
writer.finishWriting { fertig.signal() }
fertig.wait()
print("Video ohne Ton fertig: \(writer.status == .completed)")

// ------------------------------------------------------------------ Ton dazu (AAC) und als MP4 exportieren
let komp = AVMutableComposition()
let vAsset = AVURLAsset(url: nurVideoURL), aAsset = AVURLAsset(url: tonURL)
let vSpur = komp.addMutableTrack(withMediaType: .video, preferredTrackID: kCMPersistentTrackID_Invalid)!
let aSpur = komp.addMutableTrack(withMediaType: .audio, preferredTrackID: kCMPersistentTrackID_Invalid)!
let laenge = vAsset.duration
try! vSpur.insertTimeRange(CMTimeRange(start: .zero, duration: laenge), of: vAsset.tracks(withMediaType: .video)[0], at: .zero)
let aLaenge = CMTimeMinimum(laenge, aAsset.duration)
try! aSpur.insertTimeRange(CMTimeRange(start: .zero, duration: aLaenge), of: aAsset.tracks(withMediaType: .audio)[0], at: .zero)
try? FileManager.default.removeItem(at: zielURL)
let export = AVAssetExportSession(asset: komp, presetName: AVAssetExportPreset1920x1080)!
export.outputURL = zielURL
export.outputFileType = .mp4
export.shouldOptimizeForNetworkUse = true
let exportFertig = DispatchSemaphore(value: 0)
export.exportAsynchronously { exportFertig.signal() }
exportFertig.wait()
print("Export: \(export.status == .completed ? "OK" : "FEHLER \(String(describing: export.error))")")
try? FileManager.default.removeItem(at: nurVideoURL)
