import com.comsol.model.*;
import com.comsol.model.util.*;

/* Fixed phase-window model. Only numeric literals are inserted by pcm_transient.py. */
public class PmPcm {
    static final double[] P = { /*PM_INPUTS_SI*/ };
    static final int N = 512;

    static Model solve(int count) {
        double area=P[0], depth=P[1], f=P[2], ea=P[3], eb=P[4], ka=P[5], kb=P[6];
        double rho=P[7], heat=P[8], dT=P[9], seconds=P[10], qmax=P[11]/area, h=P[12], cp=P[13];
        Model m = ModelUtil.create("Model");
        m.component().create("c1",true);
        m.component("c1").geom().create("g1",1);
        m.component("c1").geom("g1").create("i1","Interval");
        if (f==0 || f==1) {
            m.component("c1").geom("g1").feature("i1").set("coord",new double[]{0,1});
        } else {
            m.component("c1").geom("g1").feature("i1").set("coord",new double[]{0,f,1});
        }
        m.component("c1").geom("g1").run();

        // x and t are relative to slab depth and charging duration. u is melt fraction.
        // The apparent heat capacity spans dT, taking the hot reservoir as liquidus.
        double ref = rho*heat;
        String eps = "if(x<"+f+","+ea+","+eb+")";
        String k = "if(x<"+f+","+ka+","+kb+")";
        String latent = "(("+eps+")*"+ref+")";
        String sensible = "((("+eps+")*"+(rho*cp)+"+(1-("+eps+"))*3450000)*"+dT+")";
        String incoming = "min("+qmax+","+h*dT+"*(1-u))";
        m.component("c1").physics().create("pde","CoefficientFormPDE","g1");
        m.component("c1").physics("pde").feature("cfeq1").set("c",k+"*"+(dT*seconds/(ref*depth*depth)));
        m.component("c1").physics("pde").feature("cfeq1").set("da","("+latent+"+"+sensible+")/"+ref);
        m.component("c1").physics("pde").feature("cfeq1").set("f","0");
        m.component("c1").physics("pde").create("flux","FluxBoundary",0);
        m.component("c1").physics("pde").feature("flux").selection().set(1);
        m.component("c1").physics("pde").feature("flux").set("g",incoming+"*"+(seconds/(ref*depth)));
        m.component("c1").cpl().create("intop1","Integration");
        m.component("c1").cpl("intop1").selection().all();
        m.component("c1").cpl().create("qin","Integration");
        m.component("c1").cpl("qin").selection().geom("g1",0);
        m.component("c1").cpl("qin").selection().set(1);
        m.component("c1").mesh().create("mesh1");
        m.component("c1").mesh("mesh1").create("edg1","Edge");
        m.component("c1").mesh("mesh1").feature("edg1").create("dis1","Distribution");
        m.component("c1").mesh("mesh1").feature("edg1").feature("dis1").set("numelem",count);
        m.component("c1").mesh("mesh1").run();
        m.study().create("std1");
        m.study("std1").create("time","Transient");
        StringBuilder t=new StringBuilder("0");
        for(int i=1;i<=N;++i) t.append(" ").append((double)i*i/(N*N));
        m.study("std1").feature("time").set("tlist",t.toString());
        m.study("std1").feature("time").set("usertol","on");
        m.study("std1").feature("time").set("rtol","1e-6");
        // This semidiscrete PDE has a positive mass matrix and no algebraic constraints.
        // Use the exact initial condition, without COMSOL's backward Euler startup shift.
        m.study("std1").createAutoSequences("all");
        m.sol("sol1").feature("t1").set("consistent","off");
        m.sol("sol1").runAll();
        m.result().numerical().create("history","EvalGlobal");
        m.result().numerical("history").set("expr",new String[]{"t","qin("+incoming+")","intop1("+latent+"*u)","intop1("+sensible+"*u)"});
        double[][] vals=m.result().numerical("history").getReal();
        System.out.println("PMPCM_SHAPE "+vals.length+" "+vals[0].length);
        for (int i=0;i<=N;i++) {
            System.out.println("PMPCM "+count+" "+i+" "+vals[0][i]+" "+vals[1][i]+" "+vals[2][i]+" "+vals[3][i]);
        }
        return m;
    }

    public static void main(String[] args) {
        int status = 1;
        try {
            ModelUtil.initStandalone(false);
            solve(24);
            ModelUtil.remove("Model");
            solve(48).save("result.mph");
            ModelUtil.disconnect();
            System.out.println("PMPCM_END");
            status = 0;
        } catch (Exception ex) {
            ex.printStackTrace();
        }
        System.exit(status);
    }
}
