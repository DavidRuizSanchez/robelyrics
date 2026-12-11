// OCR de las páginas de un libro con Vision (macOS), para `libro_a_texto.py`.
//
// Corre en el HOST (la Mac), no en docker: Vision es de Apple. Lee fotos (jpg, png,
// heic…) o PDF (cada página se renderiza a 300 ppp) y escribe un JSON con cada
// línea reconocida y su caja, en coordenadas de 0 a 1 con el origen ARRIBA a la
// izquierda. Las cajas son las que permiten rehacer los párrafos (sangría) y tirar
// cabeceras y números de página (posición).
//
// Uso:
//   swift api/scripts/research/ocr_vision.swift salida.json pag001.jpg pag002.jpg …
//   swift api/scripts/research/ocr_vision.swift salida.json libro.pdf
// El orden de las páginas es el de los argumentos.
import AppKit
import Foundation
import PDFKit
import Vision

struct Linea: Codable { let texto: String; let x: Double; let y: Double; let w: Double; let h: Double; let confianza: Double }
struct Pagina: Codable { let fichero: String; let pagina: Int; let lineas: [Linea] }

func reconocer(_ imagen: CGImage) throws -> [Linea] {
    let peticion = VNRecognizeTextRequest()
    peticion.recognitionLevel = .accurate
    peticion.recognitionLanguages = ["es-ES"]
    peticion.usesLanguageCorrection = true
    try VNImageRequestHandler(cgImage: imagen, options: [:]).perform([peticion])
    return (peticion.results ?? []).compactMap { obs in
        guard let mejor = obs.topCandidates(1).first else { return nil }
        let b = obs.boundingBox  // origen abajo a la izquierda
        return Linea(texto: mejor.string, x: b.minX, y: 1 - b.maxY, w: b.width, h: b.height,
                     confianza: Double(mejor.confidence))
    }
}

func imagenDePDF(_ pagina: PDFPage) -> CGImage? {
    let caja = pagina.bounds(for: .mediaBox)
    let escala: CGFloat = 300 / 72
    let ancho = Int(caja.width * escala), alto = Int(caja.height * escala)
    guard let ctx = CGContext(data: nil, width: ancho, height: alto, bitsPerComponent: 8,
                              bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                              bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return nil }
    ctx.setFillColor(NSColor.white.cgColor)
    ctx.fill(CGRect(x: 0, y: 0, width: ancho, height: alto))
    ctx.scaleBy(x: escala, y: escala)
    pagina.draw(with: .mediaBox, to: ctx)
    return ctx.makeImage()
}

let args = CommandLine.arguments
guard args.count >= 3 else {
    FileHandle.standardError.write("uso: ocr_vision.swift salida.json fichero…\n".data(using: .utf8)!)
    exit(2)
}
var paginas: [Pagina] = []
var numero = 0
for ruta in args.dropFirst(2) {
    let url = URL(fileURLWithPath: ruta)
    if url.pathExtension.lowercased() == "pdf" {
        guard let doc = PDFDocument(url: url) else { fatalError("no se abre \(ruta)") }
        for i in 0..<doc.pageCount {
            numero += 1
            guard let p = doc.page(at: i), let img = imagenDePDF(p) else { continue }
            paginas.append(Pagina(fichero: url.lastPathComponent, pagina: numero, lineas: try reconocer(img)))
        }
    } else {
        numero += 1
        guard let ns = NSImage(contentsOf: url),
              let img = ns.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
            fatalError("no se abre \(ruta)")
        }
        paginas.append(Pagina(fichero: url.lastPathComponent, pagina: numero, lineas: try reconocer(img)))
    }
    FileHandle.standardError.write("ocr: \(url.lastPathComponent) (\(numero) páginas)\n".data(using: .utf8)!)
}
let enc = JSONEncoder()
enc.outputFormatting = [.prettyPrinted]
try enc.encode(paginas).write(to: URL(fileURLWithPath: args[1]))
