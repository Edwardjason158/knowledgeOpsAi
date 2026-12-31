import { Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

const COLORS = { commits: "#4f46e5", issues: "#f59e0b", pull_requests: "#10b981", emails: "#e11d48" };
const PIE = ["#10b981", "#8b5cf6", "#f59e0b", "#64748b", "#0ea5e9"];

export function TimelineChart({ timeline = [] }) {
  const data = timeline.map((d) => ({ ...d, label: d.date.slice(5) }));
  return (
    <div className="h-64 w-full" role="img" aria-label="Daily activity chart">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 5, right: 10, left: -20, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
          <XAxis dataKey="label" tick={{ fontSize: 11 }} interval="preserveStartEnd" />
          <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
          <Tooltip />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          {Object.entries(COLORS).map(([key, color]) => (
            <Line key={key} type="monotone" dataKey={key} name={key.replace("_", " ")} stroke={color} strokeWidth={2} dot={false} />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

export function ContributorsChart({ contributors = [] }) {
  return (
    <div className="h-64 w-full" role="img" aria-label="Commits per contributor">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={contributors.slice(0, 8)} layout="vertical" margin={{ left: 10, right: 10 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" horizontal={false} />
          <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11 }} />
          <YAxis type="category" dataKey="name" width={90} tick={{ fontSize: 11 }} />
          <Tooltip />
          <Bar dataKey="commits" fill="#4f46e5" radius={[0, 4, 4, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export function StatePie({ data = [], label }) {
  return (
    <div className="h-52 w-full" role="img" aria-label={label}>
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie data={data} dataKey="count" nameKey="state" innerRadius={40} outerRadius={70} paddingAngle={2}>
            {data.map((_, i) => (
              <Cell key={i} fill={PIE[i % PIE.length]} />
            ))}
          </Pie>
          <Tooltip />
          <Legend wrapperStyle={{ fontSize: 12 }} />
        </PieChart>
      </ResponsiveContainer>
    </div>
  );
}
