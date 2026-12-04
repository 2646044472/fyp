"""Optional float32 CPU execution of the station's already verified PyTorch weights."""
import io
import torch


class OnnxModel:
    def __init__(self, model, example, outputs, threads, dynamic_batch=False):
        import onnxruntime as ort

        graph = io.BytesIO()
        axes = {"pixels": {0: "batch"}, outputs[0]: {0: "batch"}} if dynamic_batch else None
        torch.onnx.export(model, example, graph, input_names=["pixels"], output_names=outputs,
                          opset_version=17, dynamo=False, dynamic_axes=axes)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 1
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.session = ort.InferenceSession(graph.getvalue(), opts, providers=["CPUExecutionProvider"])

    def __call__(self, pixels):
        outputs = self.session.run(None, {"pixels": pixels.contiguous().numpy()})
        values = tuple(torch.from_numpy(out) for out in outputs)
        return values[0] if len(values) == 1 else values


@torch.inference_mode()
def accelerate(fpn, encoder, threads):
    generator = torch.Generator().manual_seed(71)
    canvas = torch.randn(1, 3, 320, 256, generator=generator)
    crops = torch.randn(5, 1, 128, 128, generator=generator).expand(-1, 3, -1, -1)
    localizer = OnnxModel(fpn, canvas, ["corners", "confidence"], threads)
    embedder = OnnxModel(encoder, crops[:1], ["embedding"], threads, dynamic_batch=True)
    for image in (canvas, canvas * .3):
        expected_quad, expected_conf = fpn(image)
        quad, conf = localizer(image)
        torch.testing.assert_close(quad, expected_quad, rtol=0, atol=.01)
        torch.testing.assert_close(conf, expected_conf, rtol=0, atol=1e-5)
    for batch in (crops[:1], crops):
        torch.testing.assert_close(embedder(batch), encoder(batch), rtol=0, atol=1e-5)
    return localizer, embedder
