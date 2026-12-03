// src/main/scala/pvu/Elaborate.scala
package pvu

import chisel3._
import chisel3.stage._
import circt.stage.ChiselStage
import chisel3.util._


object Elaborate extends App{
    var filltlflag = Array[String]()
    var firtoolOpts = Array[String]()
    val preserveAggregate = sys.env.getOrElse("DFPVU_PRESERVE_AGGREGATE", "all")
    require(Set("all", "none").contains(preserveAggregate),
        "DFPVU_PRESERVE_AGGREGATE must be all or none")

    filltlflag = filltlflag ++ Array(
        "--target-dir", "vsrc",
        "--target:systemverilog"
        )
    firtoolOpts = firtoolOpts ++ Array(
    s"--preserve-aggregate=$preserveAggregate",
    "--disable-all-randomization"
)
    if (preserveAggregate == "none") {
        firtoolOpts = firtoolOpts ++ Array(
            "--lowering-options=disallowLocalVariables,disallowPackedArrays"
        )
    }

    ChiselStage.emitSystemVerilogFile(
        new PvuTop(
            MAX_POSIT_WIDTH = 32, 
            MAX_VECTOR_SIZE = 4, 
            MAX_ALIGN_WIDTH = 30, 
            ES = 2,
            FLOAT_MODE = 3
        ),
        filltlflag,
        firtoolOpts
    )
}
