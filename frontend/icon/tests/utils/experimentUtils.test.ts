import { isGlobalNamespace } from "../../src/utils/experimentUtils";

describe("experimentUtils: isGlobalNamespace", () => {
  it("accepts any module of the globals package", () => {
    expect(isGlobalNamespace("experiment_library.globals.global_parameters")).toBe(
      true,
    );
    expect(isGlobalNamespace("experiment_library.globals.cooling")).toBe(true);
  });

  it("rejects experiment namespaces", () => {
    expect(
      isGlobalNamespace("experiment_library.experiments.exp_globals.ExpGlobals.Exp"),
    ).toBe(false);
  });
});
