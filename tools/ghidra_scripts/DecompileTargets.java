// Decompiles functions at explicit code addresses or referrers to strings.
// Args: 1006601a | str:10052df8 | kw:Calibrat
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Data;
import ghidra.program.model.listing.DataIterator;
import ghidra.program.model.listing.Function;
import ghidra.program.model.symbol.Reference;

import java.io.File;
import java.io.FileWriter;
import java.io.PrintWriter;
import java.util.LinkedHashSet;
import java.util.Set;

public class DecompileTargets extends GhidraScript {
    private DecompInterface decomp;
    private File outDir;
    private String prefix;

    @Override
    public void run() throws Exception {
        outDir = new File("E:/Escritorio/XboxController/build/ghidra-output");
        outDir.mkdirs();
        prefix = currentProgram.getName().replaceAll("[^A-Za-z0-9_.-]", "_");
        decomp = new DecompInterface();
        decomp.toggleCCode(true);
        decomp.toggleSyntaxTree(true);
        decomp.openProgram(currentProgram);

        Set<Function> functions = new LinkedHashSet<>();
        for (String arg : getScriptArgs()) {
            if (arg.startsWith("str:")) {
                long value = Long.parseUnsignedLong(arg.substring(4).replace("0x", ""), 16);
                Address address = toAddr(value);
                int count = 0;
                for (Reference ref : getReferencesTo(address)) {
                    Function f = getFunctionContaining(ref.getFromAddress());
                    if (f != null) {
                        functions.add(f);
                        count++;
                    }
                }
                println("string " + address + ": " + count + " referrer(s)");
            } else if (arg.startsWith("kw:")) {
                for (String keyword : arg.substring(3).split(",")) {
                    collectStringFunctions(keyword, functions);
                }
            } else {
                long value = Long.parseUnsignedLong(arg.replace("0x", ""), 16);
                Address address = toAddr(value);
                Function f = getFunctionContaining(address);
                if (f == null) {
                    disassemble(address);
                    f = createFunction(address, "fn_" + Long.toHexString(value));
                }
                if (f != null) {
                    functions.add(f);
                }
                println("target " + address + ": " + (f == null ? "no function" : f.getName()));
            }
        }

        println("decompiling " + functions.size() + " functions");
        for (Function f : functions) {
            if (monitor.isCancelled()) {
                break;
            }
            DecompileResults result = decomp.decompileFunction(f, 120, monitor);
            File out = new File(
                outDir,
                prefix + "_" + String.format("%08x", f.getEntryPoint().getOffset()) + ".c"
            );
            try (PrintWriter writer = new PrintWriter(new FileWriter(out))) {
                writer.println("// entry: " + f.getEntryPoint());
                writer.println("// name:  " + f.getName());
                if (result.getDecompiledFunction() != null) {
                    writer.println(result.getDecompiledFunction().getC());
                } else {
                    writer.println("// decompile failed: " + result.getErrorMessage());
                }
            }
            println("wrote " + out.getName());
        }
        decomp.dispose();
    }

    private void collectStringFunctions(String keyword, Set<Function> functions) {
        DataIterator iterator = currentProgram.getListing().getDefinedData(true);
        int found = 0;
        while (iterator.hasNext() && !monitor.isCancelled()) {
            Data data = iterator.next();
            Object value = data.getValue();
            if (!(value instanceof String)) {
                continue;
            }
            if (!((String) value).contains(keyword)) {
                continue;
            }
            for (Reference ref : getReferencesTo(data.getAddress())) {
                Function f = getFunctionContaining(ref.getFromAddress());
                if (f != null) {
                    functions.add(f);
                    found++;
                }
            }
        }
        println("keyword " + keyword + ": " + found + " references");
    }
}
