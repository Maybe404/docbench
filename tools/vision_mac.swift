// Standalone macOS 26+ runner. Reads PNGs exported by tools.selection_inputs.
// No application credentials or reference labels are needed.
import CryptoKit
import Foundation
import Vision

struct Input: Decodable {
    let pack: String
    let id: String
    let input_sha256: String
    let images: [String]
}
struct Anchor: Codable, Equatable {
    let r: Int, c: Int, rs: Int, cs: Int
    let text: String
}
struct Page: Encodable {
    let text: String
    let tables: [[Anchor]]
    let observations: [DocumentObservation]
}
struct Response: Encodable {
    let id: String, pack: String, input_sha256: String
    let images: [String], pages: [Page]
    let elapsed: Double
    let system: String, revision: String
    let languages: [String], languageCorrection: Bool
}

enum InputError: Error { case invalid, duplicate, incomplete }

@main
struct LocalVision {
    static func main() async throws {
        guard CommandLine.arguments.count == 3 else { throw InputError.invalid }
        let manifest = URL(fileURLWithPath: CommandLine.arguments[1])
        let directory = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let inputs = try JSONDecoder().decode([Input].self, from: Data(contentsOf: manifest))
        let encoder = JSONEncoder()
        var request = RecognizeDocumentsRequest()
        let languages = ["zh-Hans", "en-US"]
        request.textRecognitionOptions.recognitionLanguages = languages.map { Locale.Language(identifier: $0) }
        for (index, input) in inputs.enumerated() {
            guard input.id.range(of: "^[A-Za-z0-9_-]{1,80}$",options:.regularExpression) != nil,
                  !input.images.isEmpty else { throw InputError.invalid }
            let output = directory.appendingPathComponent(input.id + ".json")
            if FileManager.default.fileExists(atPath: output.path) {
                let saved = try JSONDecoder().decode(Input.self, from: Data(contentsOf: output))
                guard saved.id == input.id && saved.input_sha256 == input.input_sha256
                    && saved.pack == input.pack && saved.images == input.images else { throw InputError.invalid }
                continue
            }
            var pages = [Page]()
            let start = ProcessInfo.processInfo.systemUptime
            for name in input.images {
                guard name.range(of: "^[a-f0-9]{64}[.]png$",options:.regularExpression) != nil
                    else { throw InputError.invalid }
                let file = manifest.deletingLastPathComponent().appendingPathComponent(name)
                let data = try Data(contentsOf: file)
                let digest = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
                guard digest + ".png" == name else { throw InputError.invalid }
                let result = try await request.perform(on: data)
                var tables = [[Anchor]]()
                for observation in result {
                    for t in observation.document.tables {
                        var cells = [Anchor]()
                        for row in t.rows {
                            for v in row {
                                let r = v.rowRange, c = v.columnRange
                                let a = Anchor(r: r.lowerBound+1, c: c.lowerBound+1, rs: r.count,
                                               cs: c.count, text: v.content.text.transcript)
                                if let old = cells.first(where: { $0.r == a.r && $0.c == a.c }) {
                                    guard a == old else { throw InputError.duplicate }
                                } else {
                                    cells.append(a)
                                }
                            }
                        }
                        guard !cells.isEmpty else { throw InputError.incomplete }
                        tables.append(cells)
                    }
                }
                let text = result.map { $0.document.text.transcript }.joined(separator: "\n")
                pages.append(Page(text: text, tables: tables, observations: result))
            }
            let elapsed = ProcessInfo.processInfo.systemUptime - start
            let response = Response(id: input.id, pack: input.pack, input_sha256: input.input_sha256,
                                    images: input.images, pages: pages, elapsed: elapsed,
                                    system: ProcessInfo.processInfo.operatingSystemVersionString,
                                    revision: String(describing: request.revision), languages: languages,
                                    languageCorrection: request.textRecognitionOptions.useLanguageCorrection)
            try encoder.encode(response).write(to: output, options: .atomic)
            print(index, input.id, pages.count, elapsed)
            fflush(stdout)
        }
    }
}
