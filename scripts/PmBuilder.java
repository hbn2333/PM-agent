import com.comsol.model.*;
import com.comsol.model.util.ModelUtil;
import java.io.*;
import java.util.*;

/** Constructive steady scalar FEM model, with numerical SI inputs only.
 * The unknown is temperature in degC or the indicated SI field. Distances in m.
 * -div(k grad u) + a dot grad u = f; default exterior flux is zero.
 */
public class PmBuilder {
    static final double[] P={ /*PM_PARAMS*/ };
    static final double[][] G={ /*PM_GEOMETRY*/ }, B={ /*PM_BOUNDARIES*/ }, R={ /*PM_REGIONS*/ };
    static final int dim=(int)P[0], physics=(int)P[1];
    static final String[] names={"Temperature (degC)","Concentration (mol/m^3)","Potential (V)",
                                 "Darcy pressure (Pa)","Axial velocity (m/s)"};
    static String stage="geometry";

    static void geometry(Model m) {
        m.component().create("c1",true);
        var c=m.component("c1");
        c.geom().create("g1",dim);
        var g=c.geom("g1");
        String body=null;
        for (int i=0;i<G.length;i++) {
            double[] a=G[i];
            String tag="shape"+i;
            int kind=(int)a[1];
            String type=kind==0 ? (dim==2?"Rectangle":"Block") :
                        kind==1 ? (dim==2?"Circle":"Sphere") : "Cylinder";
            g.create(tag,type);
            var s=g.feature(tag);
            s.set("pos",Arrays.copyOfRange(a,2,2+dim));
            if (kind==0) s.set("size",Arrays.copyOfRange(a,5,5+dim));
            else {
                s.set("r",a[8]);
                if (kind==2) s.set("h",a[7]);
            }
            if (i==0) body=tag;
            else {
                String next="op"+i;
                boolean subtract=a[0]==1;
                g.create(next,subtract?"Difference":"Union");
                var f=g.feature(next);
                if (subtract) {
                    f.selection("input").set(body);
                    f.selection("input2").set(tag);
                } else {
                    f.selection("input").set(new String[]{body,tag});
                    f.set("intbnd",true);
                }
                body=next;
            }
        }
        g.run();
        if (g.getNDomains()==0) throw new IllegalArgumentException("Empty solid");
    }

    // Selections address complete CAD entities. Never select only part of a face.
    static int[] select(Model m, String tag, int d, double[] limits, int offset) {
        var c=m.component("c1");
        c.selection().create(tag,"Box");
        var box=c.selection(tag);
        box.set("entitydim",d);
        box.set("condition","allvertices");
        for (int j=0;j<dim;j++) {
            String axis="xyz".substring(j,j+1);
            double tol=(P[9+2*j]-P[8+2*j])*1e-8;
            box.set(axis+"min",limits[offset+2*j]-tol);
            box.set(axis+"max",limits[offset+2*j+1]+tol);
        }
        return box.entities();
    }

    static void materials(Model m) {
        stage="region";
        var c=m.component("c1");
        int domains=c.geom("g1").getNDomains();
        int[] group=new int[domains+1];
        for (int i=0;i<R.length;i++) {
            stage="region "+(i+1);
            int[] ids=select(m,"region"+i,dim,R[i],2);
            if (ids.length==0) throw new IllegalArgumentException("No domain in region "+i);
            for (int id:ids) {
                if (group[id]!=0) throw new IllegalArgumentException("Overlapping regions");
                group[id]=i+1;
            }
        }
        stage="region";
        for (int j=0;j<=R.length;j++) {
            int k=j;
            int[] ids=java.util.stream.IntStream.rangeClosed(1,domains).filter(i->group[i]==k).toArray();
            if (ids.length==0) continue;
            String tag="material"+j;
            c.variable().create(tag);
            var v=c.variable(tag);
            v.selection().geom("g1",dim);
            v.selection().set(ids);
            m.param().set("pmK"+j,j==0?P[2]:R[j-1][0]);
            m.param().set("pmF"+j,j==0?P[3]:R[j-1][1]);
            v.set("pmK","pmK"+j);
            v.set("pmF","pmF"+j);
        }
        c.physics().create("pde","CoefficientFormPDE","g1");
        var pde=c.physics("pde");
        pde.label(names[physics]);
        pde.prop("ShapeProperty").set("order",2);
        var eq=pde.feature("cfeq1");
        eq.set("c","pmK*1[m^2]");
        eq.set("f","pmF");
        String[] advection=new String[dim];
        for (int j=0;j<dim;j++) advection[j]=P[4+j]+"[m]";
        eq.set("be",advection);
    }

    static void boundaries(Model m) {
        stage="boundary";
        var c=m.component("c1");
        var g=c.geom("g1");
        var pde=c.physics("pde");
        Set<Integer> exterior=new TreeSet<>(),used=new HashSet<>(),anchored=new HashSet<>();
        List<int[]> interfaces=new ArrayList<>();
        for (int id=1;id<=g.getNBoundaries();id++) {
            int[] adjacent=g.getAdj(dim-1,dim,id);
            if (adjacent.length==1) exterior.add(id);
            else if (adjacent.length==2) interfaces.add(adjacent);
        }
        for (int i=0;i<B.length;i++) {
            stage="boundary "+(i+1);
            double[] b=B[i];
            int[] ids=Arrays.stream(select(m,"wall"+i,dim-1,b,3)).filter(exterior::contains).toArray();
            if (ids.length==0) throw new IllegalArgumentException("No exterior face in boundary "+i);
            for (int id:ids) {
                if (!used.add(id)) throw new IllegalArgumentException("Duplicate boundary condition");
                if (b[0]!=1) anchored.add(g.getAdj(dim-1,dim,id)[0]);
            }
            String tag="bc"+i;
            pde.create(tag,b[0]==0?"DirichletBoundary":"FluxBoundary",dim-1);
            var bc=pde.feature(tag);
            bc.selection().set(ids);
            String value="pmValue"+i;
            m.param().set(value,b[1]);
            if (b[0]==0) bc.set("r",value);
            else if (b[0]==1) bc.set("g",value+"*1[m]");
            else {
                String h="pmTransfer"+i;
                m.param().set(h,b[2]);
                bc.set("g",value+"*"+h+"*1[m]");
                bc.set("q",h+"*1[m]");
            }
        }
        stage="boundary";
        // Each connected component needs at least one value or exchange condition.
        boolean changed=true;
        while (changed) {
            changed=false;
            for (int[] adj:interfaces) {
                if (anchored.contains(adj[0])) changed|=anchored.add(adj[1]);
                if (anchored.contains(adj[1])) changed|=anchored.add(adj[0]);
            }
        }
        if (anchored.size()!=g.getNDomains()) throw new IllegalArgumentException("Unconstrained domain");
        c.cpl().create("wallInt","Integration");
        c.cpl("wallInt").selection().geom("g1",dim-1);
        c.cpl("wallInt").selection().set(exterior.stream().mapToInt(i->i).toArray());
        c.cpl().create("bodyInt","Integration");
        c.cpl("bodyInt").selection().all();
        for (String op:new String[]{"Maximum","Minimum"}) {
            c.cpl().create(op,op);
            c.cpl(op).selection().all();
            c.cpl(op).set("points","lagrange");
            c.cpl(op).set("lagrange","6");
        }
    }

    static int mesh(Model m) {
        stage="mesh";
        var c=m.component("c1");
        c.mesh().create("mesh1");
        var mesh=c.mesh("mesh1");
        mesh.feature("size").set("custom","on");
        mesh.feature("size").set("hmin",P[7]/100);
        mesh.feature("size").set("hmax",P[7]);
        mesh.create("free",dim==2?"FreeTri":"FreeTet");
        mesh.run();
        int count=mesh.getNumElem(dim==2?"tri":"tet");
        if (count<=0) throw new IllegalArgumentException("No elements");
        return count;
    }

    static double sample(Model m, int sx, int sy, double[][] metrics) throws IOException {
        stage="sample";
        double[][] xy=new double[dim][sx*sy];
        for (int j=0;j<sy;j++) for (int i=0;i<sx;i++) {
            xy[0][j*sx+i]=P[8]+(P[9]-P[8])*i/(sx-1);
            xy[1][j*sx+i]=P[10]+(P[11]-P[10])*j/(sy-1);
        }
        m.result().numerical().create("field","Interp");
        var field=m.result().numerical("field");
        field.set("expr",new String[]{"u"});
        field.set("ext",0.);
        for (double fraction:new double[]{.5,.25,.75,.125,.875}) {
            double z=dim==3?P[12]+(P[13]-P[12])*fraction:0.;
            if (dim==3) Arrays.fill(xy[2],z);
            field.setInterpolationCoordinates(xy);
            double[] data=field.getData()[0][0];
            if (data.length!=sx*sy) throw new IllegalStateException("Incomplete samples");
            if (Arrays.stream(data).noneMatch(Double::isFinite)) continue;
            try (var out=new BufferedWriter(new FileWriter("field.csv"))) {
                out.write("x_m,y_m,z_m,value\n");
                for (int i=0;i<data.length;i++) {
                    out.write(xy[0][i]+","+xy[1][i]+","+z+",");
                    if (Double.isFinite(data[i])) {
                        // An interpolated extremum can lie between Lagrange evaluation points.
                        metrics[0][0]=Math.min(metrics[0][0],data[i]);
                        metrics[1][0]=Math.max(metrics[1][0],data[i]);
                        out.write(Double.toString(data[i]));
                    }
                    out.write("\n");
                }
            }
            return z;
        }
        throw new IllegalStateException("No in-domain sample");
    }

    static void solve() throws Exception {
        Model m=ModelUtil.create("Model");
        geometry(m);
        materials(m);
        boundaries(m);
        int elements=mesh(m);
        stage="solve";
        m.study().create("std1");
        m.study("std1").create("stat","Stationary");
        m.study("std1").run();
        m.result().numerical().create("check","EvalGlobal");
        String flux="(-pmK*(nx*ux+ny*uy"+(dim==3?"+nz*uz":"")+")*1[m])";
        m.result().numerical("check").set("expr",new String[]{
            "Minimum(u)","Maximum(u)","bodyInt(u)/bodyInt(1)","bodyInt(1)","bodyInt(u)",
            "bodyInt(pmF)","wallInt("+flux+")","bodyInt(abs(pmF))+wallInt(abs("+flux+"))"});
        double[][] metrics=m.result().numerical("check").getReal();
        int sx=129,sy=97;
        double z=sample(m,sx,sy,metrics);
        stage="save";
        m.result().create("pg1",dim==2?"PlotGroup2D":"PlotGroup3D");
        var plot=m.result("pg1");
        plot.label(names[physics]);
        plot.create("surf1","Surface");
        plot.feature("surf1").set("expr","u");
        plot.feature("surf1").set("descr",plot.label());
        m.save("result.mph");
        String line="PMBUILDER "+dim+" "+physics+" "+elements+" "+m.component("c1").geom("g1").getNDomains()+" "+sx+" "+sy+" "+z;
        for (double[] metric:metrics) line+=" "+metric[0];
        System.out.println(line);
        ModelUtil.remove("Model");
    }

    public static void main(String[] args) {
        int status=1;
        try {
            ModelUtil.initStandalone(false);
            System.out.println("PM_THREADS "+Runtime.getRuntime().availableProcessors());
            solve();
            ModelUtil.disconnect();
            System.out.println("PMBUILDER_END");
            status=0;
        } catch (Exception ex) {
            System.out.println("PMBUILD_ERROR "+stage);
            ex.printStackTrace();
        }
        System.exit(status);
    }
}
