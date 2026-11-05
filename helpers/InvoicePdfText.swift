import Foundation
import PDFKit
let args=CommandLine.arguments
 guard args.count==2,let document=PDFDocument(url:URL(fileURLWithPath:args[1])),document.pageCount<=50 else {fputs("Cannot read invoice PDF\n",stderr);exit(2)}
let text=(0..<document.pageCount).compactMap{document.page(at:$0)?.string}.joined(separator:"\n")
let data=try JSONSerialization.data(withJSONObject:["text":text,"pages":document.pageCount])
FileHandle.standardOutput.write(data)
