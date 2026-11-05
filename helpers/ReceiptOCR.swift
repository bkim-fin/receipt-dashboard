import AppKit
import Foundation
import PDFKit
import Vision

struct OCRLine: Encodable {
    let text: String
    let confidence: Float
}

struct OCRResult: Encodable {
    let file: String
    let text: String
    let average_confidence: Float
    let lines: [OCRLine]
}

enum OCRError: Error {
    case imageLoadFailed(String)
    case pdfLoadFailed(String)
    case cgImageFailed
}

func cgImages(from url: URL) throws -> [CGImage] {
    if url.pathExtension.lowercased() == "pdf" {
        guard let document = PDFDocument(url: url) else {
            throw OCRError.pdfLoadFailed(url.path)
        }
        var images: [CGImage] = []
        for index in 0..<document.pageCount {
            guard let page = document.page(at: index) else { continue }
            let bounds = page.bounds(for: .mediaBox)
            let scale: CGFloat = 2.0
            let width = Int(bounds.width * scale)
            let height = Int(bounds.height * scale)
            guard let context = CGContext(
                data: nil,
                width: width,
                height: height,
                bitsPerComponent: 8,
                bytesPerRow: 0,
                space: CGColorSpaceCreateDeviceRGB(),
                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
            ) else { continue }
            context.setFillColor(NSColor.white.cgColor)
            context.fill(CGRect(x: 0, y: 0, width: width, height: height))
            context.saveGState()
            context.scaleBy(x: scale, y: scale)
            page.draw(with: .mediaBox, to: context)
            context.restoreGState()
            if let image = context.makeImage() {
                images.append(image)
            }
        }
        return images
    }

    guard let nsImage = NSImage(contentsOf: url) else {
        throw OCRError.imageLoadFailed(url.path)
    }
    var rect = CGRect(origin: .zero, size: nsImage.size)
    guard let image = nsImage.cgImage(forProposedRect: &rect, context: nil, hints: nil) else {
        throw OCRError.cgImageFailed
    }
    return [image]
}

func makeTextRequest() -> VNRecognizeTextRequest {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = true
    let preferredLanguages = ["en-US", "ko-KR"]
    if let supportedLanguages = try? request.supportedRecognitionLanguages() {
        let languages = preferredLanguages.filter { supportedLanguages.contains($0) }
        if !languages.isEmpty {
            request.recognitionLanguages = languages
        }
    } else {
        request.recognitionLanguages = ["en-US"]
    }
    return request
}

func lines(from request: VNRecognizeTextRequest) -> [OCRLine] {
    let observations = request.results ?? []
    return observations.compactMap { observation in
        guard let candidate = observation.topCandidates(1).first else { return nil }
        return OCRLine(text: candidate.string, confidence: candidate.confidence)
    }
}

func recognize(image: CGImage) throws -> [OCRLine] {
    let request = makeTextRequest()

    let handler = VNImageRequestHandler(cgImage: image, options: [:])
    try handler.perform([request])
    return lines(from: request)
}

func recognize(url: URL) throws -> [OCRLine] {
    let request = makeTextRequest()
    let handler = VNImageRequestHandler(url: url, options: [:])
    try handler.perform([request])
    return lines(from: request)
}

func run() throws {
    guard CommandLine.arguments.count == 2 else {
        fputs("Usage: receipt_ocr <image-or-pdf-path>\n", stderr)
        exit(64)
    }

    let url = URL(fileURLWithPath: CommandLine.arguments[1])
    let allLines: [OCRLine]
    if url.pathExtension.lowercased() == "pdf" {
        var pdfLines: [OCRLine] = []
        for image in try cgImages(from: url) {
            pdfLines.append(contentsOf: try recognize(image: image))
        }
        allLines = pdfLines
    } else {
        allLines = try recognize(url: url)
    }

    let text = allLines.map(\.text).joined(separator: "\n")
    let average: Float
    if allLines.isEmpty {
        average = 0
    } else {
        average = allLines.map(\.confidence).reduce(0, +) / Float(allLines.count)
    }

    let result = OCRResult(file: url.path, text: text, average_confidence: average, lines: allLines)
    let data = try JSONEncoder().encode(result)
    FileHandle.standardOutput.write(data)
    FileHandle.standardOutput.write("\n".data(using: .utf8)!)
}

do {
    try run()
} catch {
    fputs("OCR failed: \(error)\n", stderr)
    exit(1)
}
