// Render a small independent-engine chart fixture set with CoreGraphics/CoreText.
// Usage: swift render_independent_coregraphics.swift /path/to/output
import AppKit
import CoreGraphics
import CoreText
import Foundation
import ImageIO
import UniformTypeIdentifiers

struct Fixture {
    let id: String
    let width: Int
    let height: Int
    let mA: Double
    let bA: Double
    let mB: Double
    let bB: Double
    let xlim: [Double]
    let ylim: [Double]
    let stepX: Double
    let stepY: Double
    let frame: String
    let grid: Bool
    let tickDirection: String
    let legend: String
    let font: String
    let fontSize: Double
    let colorA: [CGFloat]
    let colorB: [CGFloat]
}

let fixtures: [Fixture] = [
    Fixture(id:"ind-001",width:640,height:480,mA:0.75,bA:-1,mB:-0.5,bB:1.5,xlim:[-8,8],ylim:[-6,6],stepX:2,stepY:2,frame:"rectangle",grid:true,tickDirection:"in",legend:"outside",font:"Helvetica",fontSize:14,colorA:[0.89,0.28,0.12],colorB:[0.08,0.36,0.68]),
    Fixture(id:"ind-002",width:800,height:600,mA:0.5,bA:2,mB:1.0,bB:-1,xlim:[-8,8],ylim:[-7,7],stepX:2,stepY:1,frame:"l_axis",grid:false,tickDirection:"out",legend:"inside_ul",font:"Arial",fontSize:15,colorA:[0.12,0.48,0.34],colorB:[0.43,0.28,0.68]),
    Fixture(id:"ind-003",width:960,height:720,mA:-1,bA:2,mB:0.5,bB:-1,xlim:[-8,8],ylim:[-7,7],stepX:2,stepY:2,frame:"rectangle",grid:true,tickDirection:"inout",legend:"outside",font:"Verdana",fontSize:16,colorA:[0.78,0.16,0.35],colorB:[0.02,0.48,0.53]),
    Fixture(id:"ind-004",width:1200,height:900,mA:0.4,bA:-2,mB:-0.8,bB:1.6,xlim:[-10,10],ylim:[-8,8],stepX:2.5,stepY:2,frame:"l_axis",grid:true,tickDirection:"in",legend:"inside_ur",font:"Times New Roman",fontSize:18,colorA:[0.18,0.52,0.32],colorB:[0.39,0.30,0.67]),
    Fixture(id:"ind-005",width:640,height:480,mA:-0.6,bA:1.2,mB:0.8,bB:-1.6,xlim:[-8,8],ylim:[-6,6],stepX:2,stepY:2,frame:"rectangle",grid:false,tickDirection:"out",legend:"outside",font:"Arial",fontSize:14,colorA:[0.84,0.50,0.03],colorB:[0.12,0.30,0.39]),
    Fixture(id:"ind-006",width:800,height:600,mA:0.4,bA:-0.6,mB:0.8,bB:-2.2,xlim:[-8,8],ylim:[-7,7],stepX:2,stepY:1,frame:"l_axis",grid:true,tickDirection:"inout",legend:"inside_ul",font:"Helvetica",fontSize:15,colorA:[0.89,0.28,0.12],colorB:[0.08,0.36,0.68]),
    Fixture(id:"ind-007",width:960,height:720,mA:0.65,bA:0.5,mB:-0.9,bB:-1,xlim:[-9,9],ylim:[-7,7],stepX:1.5,stepY:2,frame:"rectangle",grid:false,tickDirection:"in",legend:"outside",font:"Verdana",fontSize:16,colorA:[0.12,0.48,0.34],colorB:[0.43,0.28,0.68]),
    Fixture(id:"ind-008",width:1200,height:900,mA:-0.75,bA:-1,mB:0.35,bB:2,xlim:[-10,10],ylim:[-8,8],stepX:2,stepY:2,frame:"l_axis",grid:true,tickDirection:"out",legend:"inside_ur",font:"Times New Roman",fontSize:18,colorA:[0.78,0.16,0.35],colorB:[0.02,0.48,0.53])
]

func ticks(_ limits: [Double], _ step: Double) -> [Double] {
    let first = ceil((limits[0] - 1e-9) / step) * step
    let last = floor((limits[1] + 1e-9) / step) * step
    if first > last { return [] }
    return stride(from: first, through: last + step * 0.1, by: step).map { ($0 * 1_000_000).rounded() / 1_000_000 }
}

func cgColor(_ rgb: [CGFloat]) -> CGColor { CGColor(red: rgb[0], green: rgb[1], blue: rgb[2], alpha: 1) }

func drawText(_ text: String, x: CGFloat, y: CGFloat, fontName: String, size: Double,
              color: CGColor, context: CGContext) -> CGFloat {
    let font = CTFontCreateWithName(fontName as CFString, size, nil)
    let attributes = [kCTFontAttributeName: font, kCTForegroundColorAttributeName: color] as CFDictionary
    let line = CTLineCreateWithAttributedString(CFAttributedStringCreate(nil, text as CFString, attributes)!)
    let width = CGFloat(CTLineGetTypographicBounds(line, nil, nil, nil))
    context.textPosition = CGPoint(x: x, y: y)
    CTLineDraw(line, context)
    return width
}

func mapX(_ value: Double, _ fixture: Fixture, _ box: [String: Double]) -> CGFloat {
    CGFloat(box["left"]! + (value - fixture.xlim[0]) / (fixture.xlim[1] - fixture.xlim[0]) * (box["right"]! - box["left"]!))
}
func mapY(_ value: Double, _ fixture: Fixture, _ box: [String: Double]) -> CGFloat {
    CGFloat(box["bottom"]! + (value - fixture.ylim[0]) / (fixture.ylim[1] - fixture.ylim[0]) * (box["top"]! - box["bottom"]!))
}

let output = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
let images = output.appendingPathComponent("images", isDirectory: true)
try FileManager.default.createDirectory(at: images, withIntermediateDirectories: true)
var records: [[String: Any]] = []
let black = cgColor([0.05, 0.05, 0.05])
let gridColor = cgColor([0.84, 0.84, 0.84])

for f in fixtures {
    let width = f.width, height = f.height
    let colorSpace = CGColorSpaceCreateDeviceRGB()
    let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8,
                            bytesPerRow: 0, space: colorSpace,
                            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    context.setFillColor(CGColor.white)
    context.fill(CGRect(x: 0, y: 0, width: width, height: height))
    let rightMargin: CGFloat = f.legend == "outside" ? 115 : 42
    let box: [String: Double] = ["left": 65, "right": Double(width) - Double(rightMargin),
                                 "top": Double(height) - 32, "bottom": 64]
    let xt = ticks(f.xlim, f.stepX), yt = ticks(f.ylim, f.stepY)
    if f.grid {
        context.setStrokeColor(gridColor); context.setLineWidth(0.65)
        for x in xt { let px = mapX(x, f, box); context.move(to: CGPoint(x: px,y: CGFloat(box["top"]!))); context.addLine(to: CGPoint(x:px,y:CGFloat(box["bottom"]!))) }
        for y in yt { let py = mapY(y, f, box); context.move(to: CGPoint(x: CGFloat(box["left"]!),y:py)); context.addLine(to: CGPoint(x: CGFloat(box["right"]!),y:py)) }
        context.strokePath()
    }
    context.setStrokeColor(black); context.setLineWidth(1.4)
    let left = CGFloat(box["left"]!), right = CGFloat(box["right"]!), bottom = CGFloat(box["bottom"]!), top = CGFloat(box["top"]!)
    if f.frame == "rectangle" {
        context.stroke(CGRect(x:left,y:bottom,width:right-left,height:top-bottom))
    } else {
        context.move(to: CGPoint(x:left,y:bottom)); context.addLine(to: CGPoint(x:left,y:top))
        context.move(to: CGPoint(x:left,y:bottom)); context.addLine(to: CGPoint(x:right,y:bottom)); context.strokePath()
    }
    let tickLen: CGFloat = 5
    let labelColor = cgColor([0.05,0.05,0.05])
    for x in xt {
        let px = mapX(x,f,box); context.setStrokeColor(black); context.setLineWidth(1)
        let yStart: CGFloat = f.tickDirection == "out" ? bottom-tickLen : (f.tickDirection == "inout" ? bottom-tickLen/2 : bottom)
        let yEnd: CGFloat = f.tickDirection == "in" ? bottom+tickLen : (f.tickDirection == "inout" ? bottom+tickLen/2 : bottom)
        context.move(to: CGPoint(x:px,y:yStart)); context.addLine(to: CGPoint(x:px,y:yEnd)); context.strokePath()
        let value = x == 0 ? "0" : String(format:"%g",x)
        let tw = drawText(value,x:px-12,y:bottom-23,fontName:f.font,size:f.fontSize,color:labelColor,context:context)
        _ = tw
    }
    for y in yt {
        let py = mapY(y,f,box); context.setStrokeColor(black); context.setLineWidth(1)
        let xStart: CGFloat = f.tickDirection == "out" ? left-tickLen : (f.tickDirection == "inout" ? left-tickLen/2 : left)
        let xEnd: CGFloat = f.tickDirection == "in" ? left+tickLen : (f.tickDirection == "inout" ? left+tickLen/2 : left)
        context.move(to: CGPoint(x:xStart,y:py)); context.addLine(to: CGPoint(x:xEnd,y:py)); context.strokePath()
        let value = y == 0 ? "0" : String(format:"%g",y)
        let tw = drawText(value,x:left-10-CGFloat(value.count)*f.fontSize*0.52,y:py-5.5,fontName:f.font,size:f.fontSize,color:labelColor,context:context)
        _ = tw
    }
    _ = drawText("x",x:(left+right)/2-4,y:17,fontName:f.font,size:f.fontSize,color:labelColor,context:context)
    _ = drawText("y",x:15,y:(top+bottom)/2,fontName:f.font,size:f.fontSize,color:labelColor,context:context)
    func lineY(_ x: Double, _ m: Double, _ b: Double) -> Double { m*x+b }
    context.saveGState()
    context.clip(to: CGRect(x:left,y:bottom,width:right-left,height:top-bottom))
    for (m,b,color) in [(f.mA,f.bA,cgColor(f.colorA)),(f.mB,f.bB,cgColor(f.colorB))] {
        let xa = f.xlim[0], xb = f.xlim[1]
        context.setStrokeColor(color); context.setLineWidth(3)
        context.setLineCap(.round)
        context.move(to: CGPoint(x: mapX(xa,f,box),y: mapY(lineY(xa,m,b),f,box)))
        context.addLine(to: CGPoint(x: mapX(xb,f,box),y: mapY(lineY(xb,m,b),f,box)))
        context.strokePath()
    }
    context.restoreGState()
    let legendY: CGFloat = f.legend == "outside" ? (bottom+top)/2 : top-30
    let legendX: CGFloat = f.legend == "outside" ? right+18 : (f.legend == "inside_ul" ? left+16 : right-70)
    for (index,color,label) in [(0,cgColor(f.colorA),"A"),(1,cgColor(f.colorB),"B")] {
        let y = legendY - CGFloat(index)*25
        context.setStrokeColor(color); context.setLineWidth(3); context.move(to: CGPoint(x:legendX,y:y)); context.addLine(to: CGPoint(x:legendX+24,y:y)); context.strokePath()
        _ = drawText(label,x:legendX+31,y:y-5.5,fontName:f.font,size:f.fontSize,color:labelColor,context:context)
    }
    let cgImage = context.makeImage()!
    let imageURL = images.appendingPathComponent(f.id + ".png")
    let destination = CGImageDestinationCreateWithURL(imageURL as CFURL, UTType.png.identifier as CFString, 1, nil)!
    CGImageDestinationAddImage(destination,cgImage,nil)
    precondition(CGImageDestinationFinalize(destination))
    let tickXPixels = xt.map { Double(mapX($0,f,box)) }
    let tickYPixels = yt.map { Double(height)-Double(mapY($0,f,box)) }
    records.append([
        "image_id":f.id,"family_id":"independent-coregraphics-\(f.id)","image_path":"images/\(f.id).png",
        "width":width,"height":height,"plot_box":["left":box["left"]!,"top":Double(height)-box["top"]!,"right":box["right"]!,"bottom":Double(height)-box["bottom"]!],
        "xlim":f.xlim,"ylim":f.ylim,"step_x":f.stepX,"step_y":f.stepY,"x_ticks":xt,"y_ticks":yt,
        "x_pixels":tickXPixels,"y_pixels":tickYPixels,"m_a":f.mA,"b_a":f.bA,"m_b":f.mB,"b_b":f.bB,
        "color_a":f.colorA,"color_b":f.colorB,"font":f.font,"frame":f.frame,"grid":f.grid,
        "tick_direction":f.tickDirection,"legend":f.legend,"renderer":"Swift CoreGraphics/CoreText",
        "file_bytes":(try FileManager.default.attributesOfItem(atPath:imageURL.path)[.size] as? Int) ?? 0,
        "image_sha256": ""
    ])
}
let jsonURL = output.appendingPathComponent("renderer_truth.json")
let jsonData = try JSONSerialization.data(withJSONObject:records,options:[.prettyPrinted,.sortedKeys])
try jsonData.write(to:jsonURL)
