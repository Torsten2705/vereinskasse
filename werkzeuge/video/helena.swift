// helena "<text>" <ziel.wav> <rate>  → Sprache mit der Siri-Stimme Helena als WAV (16 bit mono)
import AVFoundation
let a = CommandLine.arguments
let text = a[1], ziel = URL(fileURLWithPath: a[2]), rate = Double(a[3])!
let s = AVSpeechSynthesizer()
let u = AVSpeechUtterance(string: text)
u.voice = AVSpeechSynthesisVoice(identifier: "com.apple.siri.natural.Helena")
var puffer: [Float] = []; var quellRate = 0.0; var zuletzt = Date(); var ende = false
s.write(u) { buf in
  guard let pcm = buf as? AVAudioPCMBuffer else { return }
  zuletzt = Date()
  if pcm.frameLength == 0 { ende = true; return }
  quellRate = pcm.format.sampleRate
  if let f = pcm.floatChannelData { puffer += UnsafeBufferPointer(start: f[0], count: Int(pcm.frameLength)) }
  else if let i = pcm.int16ChannelData { puffer += UnsafeBufferPointer(start: i[0], count: Int(pcm.frameLength)).map { Float($0) / 32768 } }
}
let start = Date()
while !ende {
  RunLoop.main.run(until: Date().addingTimeInterval(0.05))
  if !puffer.isEmpty && Date().timeIntervalSince(zuletzt) > 1.5 { break }
  if Date().timeIntervalSince(start) > 60 { fputs("Zeitüberschreitung\n", stderr); exit(1) }
}
guard !puffer.isEmpty else { fputs("Keine Sprache erzeugt\n", stderr); exit(1) }
// Stille an Anfang und Ende kürzen
let schwelle: Float = 0.003
let anf = max(0, (puffer.firstIndex { abs($0) > schwelle } ?? 0) - Int(quellRate * 0.03))
let end = min(puffer.count, (puffer.lastIndex { abs($0) > schwelle } ?? puffer.count) + Int(quellRate * 0.08))
let roh = Array(puffer[anf..<end])
// lineare Umrechnung auf Zielrate
let n = Int(Double(roh.count) * rate / quellRate)
var aus = Data(capacity: 44 + 2 * n)
func le32(_ v: Int) { var x = UInt32(v).littleEndian; aus.append(Data(bytes: &x, count: 4)) }
func le16(_ v: Int) { var x = UInt16(v).littleEndian; aus.append(Data(bytes: &x, count: 2)) }
aus.append("RIFF".data(using: .ascii)!); le32(36 + 2 * n); aus.append("WAVEfmt ".data(using: .ascii)!)
le32(16); le16(1); le16(1); le32(Int(rate)); le32(Int(rate) * 2); le16(2); le16(16)
aus.append("data".data(using: .ascii)!); le32(2 * n)
for i in 0..<n {
  let p = Double(i) * quellRate / rate, j = Int(p), f = Float(p - Double(j))
  let v = roh[min(j, roh.count - 1)] * (1 - f) + roh[min(j + 1, roh.count - 1)] * f
  le16(Int(Int16(max(-1, min(1, v)) * 32767)) & 0xFFFF)
}
try! aus.write(to: ziel)
