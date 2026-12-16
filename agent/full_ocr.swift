// 极速本地 Apple Vision 全文 OCR：从 stdin 读取 JPEG，输出全部文字和坐标 JSON。
import Foundation
import Vision
import CoreGraphics
import ImageIO

private struct BoxItem: Encodable {
    let text: String
    let x, y, w, h: Double
    let confidence: Float
}

private struct OcrResult: Encodable {
    let width, height: Int
    let items: [BoxItem]
}

let inputData = FileHandle.standardInput.readDataToEndOfFile()
guard let source = CGImageSourceCreateWithData(inputData as CFData, nil),
      let cgImage = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
    fputs("ERR: invalid image\n", stderr)
    exit(2)
}

let req = VNRecognizeTextRequest()
req.recognitionLanguages = ["zh-Hans", "en-US"]
req.recognitionLevel = .accurate
req.usesLanguageCorrection = true
req.minimumTextHeight = 0.008

do {
    try VNImageRequestHandler(cgImage: cgImage, options: [:]).perform([req])
    let W = Double(cgImage.width)
    let H = Double(cgImage.height)
    var items: [BoxItem] = []
    for obs in req.results ?? [] {
        guard let top = obs.topCandidates(1).first else { continue }
        let txt = top.string.trimmingCharacters(in: .whitespacesAndNewlines)
        if txt.isEmpty { continue }
        let b = obs.boundingBox.intersection(CGRect(x: 0, y: 0, width: 1, height: 1))
        if b.isNull || b.isEmpty { continue }
        items.append(BoxItem(
            text: txt,
            x: Double(b.midX) * W,
            y: (1.0 - Double(b.midY)) * H,
            w: Double(b.width) * W,
            h: Double(b.height) * H,
            confidence: top.confidence
        ))
    }
    items.sort { a, b in
        if abs(a.y - b.y) > 18 { return a.y < b.y }
        return a.x < b.x
    }
    let out = OcrResult(width: cgImage.width, height: cgImage.height, items: items)
    let json = try JSONEncoder().encode(out)
    FileHandle.standardOutput.write(json)
} catch {
    fputs("ERR: \(error)\n", stderr)
    exit(1)
}
