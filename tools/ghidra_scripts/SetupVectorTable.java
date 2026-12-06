// Seeds entry points for a raw Cortex-M image so auto-analysis follows code.
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;

public class SetupVectorTable extends GhidraScript {
    @Override
    public void run() throws Exception {
        Address base = currentProgram.getMinAddress();
        long reset = getInt(base.add(4)) & 0xffffffffL;
        Address resetEntry = toAddr(reset & ~1L);
        disassemble(resetEntry);
        createFunction(resetEntry, "reset_handler");
        println("reset handler seeded at " + resetEntry);

        // The reset handler loads this literal and branches to it (bx r0).
        Address appEntry = toAddr(0x1008607cL);
        disassemble(appEntry);
        createFunction(appEntry, "app_entry");
        println("application entry seeded at " + appEntry);
    }
}
